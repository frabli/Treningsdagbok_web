"""Kontroller prosjektfiler på Linux; dette kompilerer ikke Swift eller iOS."""
import json
import re
import struct
import subprocess
import unittest
import xml.etree.ElementTree as ET
import plistlib
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IPHONE = ROOT / "iphone"
APP = IPHONE / "Treningsdagbok"
PROJECT = IPHONE / "Treningsdagbok.xcodeproj"


def read_project():
    """Les OpenStep-strukturen, slik at testene følger reelle objektreferanser."""
    text = (PROJECT / "project.pbxproj").read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[{}()=;,]|[^\s{}()=;,]+', text)
    index = 0

    def take(expected=None):
        nonlocal index
        if index == len(tokens):
            raise ValueError("Ufullstendig prosjektfil")
        token = tokens[index]
        index += 1
        if expected is not None and token != expected:
            raise ValueError(f"Forventet {expected}, fikk {token}")
        return token

    def value():
        token = take()
        if token == "{":
            result = {}
            while tokens[index] != "}":
                key = take()
                key = json.loads(key) if key.startswith('"') else key
                if key in result:
                    raise ValueError(f"Duplisert prosjektnøkkel: {key}")
                take("=")
                result[key] = value()
                take(";")
            take("}")
            return result
        if token == "(":
            result = []
            while tokens[index] != ")":
                result.append(value())
                if tokens[index] != ")":
                    take(",")
            take(")")
            return result
        if token in "}=;,":
            raise ValueError(f"Uventet token: {token}")
        return json.loads(token) if token.startswith('"') else token

    result = value()
    if index != len(tokens):
        raise ValueError("Ekstra innhold etter prosjektet")
    return result


class IPhoneProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = read_project()
        cls.objects = cls.project["objects"]
        cls.root = cls.objects[cls.project["rootObject"]]
        cls.target_id, = cls.root["targets"]
        cls.target = cls.objects[cls.target_id]

    def test_all_project_references_resolve(self):
        def inspect(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    inspect(key)
                    inspect(item)
            elif isinstance(value, list):
                for item in value:
                    inspect(item)
            elif re.fullmatch(r"[A-F0-9]{24}", value):
                self.assertIn(value, self.objects)
        inspect(self.project)
        self.assertEqual(self.root["isa"], "PBXProject")
        self.assertEqual(self.target["productType"], "com.apple.product-type.application")

    def test_every_swift_file_is_built_once_and_exists(self):
        phases = [self.objects[key] for key in self.target["buildPhases"]]
        sources, = [p for p in phases if p["isa"] == "PBXSourcesBuildPhase"]
        paths = [self.objects[self.objects[key]["fileRef"]]["path"]
                 for key in sources["files"]]
        expected = {"TreningsdagbokApp.swift", "Workout.swift", "DiaryStore.swift",
                    "ContentView.swift", "WorkoutEditor.swift"}
        self.assertEqual(set(paths), expected)
        self.assertEqual(len(paths), len(expected))
        self.assertEqual({p.name for p in APP.glob("*.swift")}, expected)
        for name in paths:
            self.assertTrue((APP / name).is_file(), name)
            self.assertTrue((APP / name).read_text(encoding="utf-8").strip(), name)
        main_group = self.objects[self.root["mainGroup"]]
        groups = [self.objects[key] for key in main_group["children"]]
        app_group, = [g for g in groups if g.get("path") == "Treningsdagbok"]
        grouped = {self.objects[key]["path"] for key in app_group["children"]}
        self.assertTrue(expected.issubset(grouped))

    def test_build_settings_support_phone_tablet_and_personal_signing(self):
        project_list = self.objects[self.root["buildConfigurationList"]]
        target_list = self.objects[self.target["buildConfigurationList"]]
        self.assertEqual(len(project_list["buildConfigurations"]), 2)
        for key in project_list["buildConfigurations"]:
            settings = self.objects[key]["buildSettings"]
            self.assertEqual(settings["IPHONEOS_DEPLOYMENT_TARGET"], "17.0")
            self.assertEqual(settings["SWIFT_VERSION"], "5.0")
        for key in target_list["buildConfigurations"]:
            settings = self.objects[key]["buildSettings"]
            self.assertEqual(settings["CODE_SIGN_STYLE"], "Automatic")
            self.assertEqual(settings["DEVELOPMENT_TEAM"], "")
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "no.frank.Treningsdagbok")
            self.assertEqual(settings["TARGETED_DEVICE_FAMILY"], "1,2")
            self.assertEqual(settings["ASSETCATALOG_COMPILER_APPICON_NAME"], "AppIcon")
            self.assertEqual(settings["GENERATE_INFOPLIST_FILE"], "NO")
            self.assertTrue((IPHONE / settings["INFOPLIST_FILE"]).is_file())
        self.assertNotIn("packageReferences", self.root)
        self.assertNotIn("packageProductDependencies", self.target)

    def test_shared_scheme_runs_the_existing_app_target(self):
        scheme = ET.parse(PROJECT / "xcshareddata" / "xcschemes" /
                          "Treningsdagbok.xcscheme").getroot()
        references = scheme.findall(".//BuildableReference")
        self.assertGreaterEqual(len(references), 3)
        product = self.objects[self.target["productReference"]]
        for ref in references:
            self.assertEqual(ref.attrib["BlueprintIdentifier"], self.target_id)
            self.assertEqual(ref.attrib["BuildableName"], product["path"])
            self.assertEqual(ref.attrib["ReferencedContainer"],
                             "container:Treningsdagbok.xcodeproj")

    def test_info_enables_local_files_without_document_or_network_permissions(self):
        with (APP / "Info.plist").open("rb") as file:
            info = plistlib.load(file)
        self.assertTrue(info["UIFileSharingEnabled"])
        self.assertTrue(info["LSSupportsOpeningDocumentsInPlace"])
        self.assertEqual(info["CFBundleIdentifier"], "$(PRODUCT_BUNDLE_IDENTIFIER)")
        self.assertEqual(info["CFBundleDisplayName"], "Treningsdagbok")
        self.assertNotIn("CFBundleDocumentTypes", info)
        self.assertNotIn("NSAppTransportSecurity", info)
        self.assertNotIn("NSLocalNetworkUsageDescription", info)

    def test_asset_catalog_is_bundled_and_icon_is_valid_opaque_png(self):
        phase, = [self.objects[key] for key in self.target["buildPhases"]
                  if self.objects[key]["isa"] == "PBXResourcesBuildPhase"]
        resources = [self.objects[self.objects[key]["fileRef"]]["path"]
                     for key in phase["files"]]
        self.assertIn("Assets.xcassets", resources)
        assets = APP / "Assets.xcassets"
        for contents in assets.rglob("Contents.json"):
            self.assertEqual(json.loads(contents.read_text())["info"]["version"], 1)
        icon_dir = assets / "AppIcon.appiconset"
        manifest = json.loads((icon_dir / "Contents.json").read_text())
        icon, = manifest["images"]
        self.assertEqual(icon["size"], "1024x1024")
        self.assertEqual(icon["platform"], "ios")
        png = (icon_dir / icon["filename"]).read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        offset, compressed, header = 8, bytearray(), None
        while offset < len(png):
            length = int.from_bytes(png[offset:offset + 4], "big")
            chunk = png[offset + 4:offset + 8]
            data = png[offset + 8:offset + 8 + length]
            crc = int.from_bytes(png[offset + 8 + length:offset + 12 + length], "big")
            self.assertEqual(zlib.crc32(chunk + data), crc)
            if chunk == b"IHDR":
                header = struct.unpack(">IIBBBBB", data)
            elif chunk == b"IDAT":
                compressed.extend(data)
            self.assertNotEqual(chunk, b"tRNS")
            offset += length + 12
        self.assertEqual(offset, len(png))
        self.assertEqual(header, (1024, 1024, 8, 2, 0, 0, 0))
        self.assertEqual(len(zlib.decompress(compressed)), (1024 * 3 + 1) * 1024)

    def test_mac_control_script_has_valid_shell_syntax(self):
        result = subprocess.run(["bash", "-n", str(IPHONE / "kontroller_pa_mac.sh")],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

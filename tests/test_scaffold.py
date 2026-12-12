import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class Scaffold(unittest.TestCase):
    def test_contract_and_licence(self):
        self.assertTrue((ROOT/"CONTRACT.md").exists())
        self.assertIn("MIT", (ROOT/"LICENSE").read_text())
if __name__ == "__main__":
    unittest.main()

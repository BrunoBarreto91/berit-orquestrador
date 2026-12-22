import json, pathlib, sys, unittest
ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT/"scripts"))
from erros import decorate, ERROR_CODES

class Contrato(unittest.TestCase):
    def test_erro_nomeado_estavel(self):
        http, body = decorate({"ok": False, "motivo": "claim_perdido"})
        self.assertEqual(http, 409)
        self.assertEqual(body["erro"]["codigo"], "ORQ-409-002")
    def test_sucesso_intacto(self):
        http, body = decorate({"ok": True})
        self.assertEqual((http, body), (200, {"ok": True}))
    def test_workflows_json_validos(self):
        for p in (ROOT/"workflows").glob("*.json"):
            json.loads(p.read_text())
    def test_sem_segredo_obvio(self):
        import re
        pat = re.compile(r"ghp_|github_pat_|BEGIN .*PRIVATE KEY")
        for p in ROOT.rglob("*"):
            if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts and p.name not in ("test_contrato.py","publicar_snapshot.py"):
                self.assertIsNone(pat.search(p.read_text(errors="ignore")), str(p))
    def test_migracoes_presentes(self):
        migs = sorted((ROOT/"sql/migracoes").glob("*.sql"))
        self.assertGreaterEqual(len(migs), 2)

if __name__ == "__main__":
    unittest.main()

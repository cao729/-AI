import unittest
from contextlib import nullcontext
from unittest.mock import patch

from app import providers


class ProviderModeTests(unittest.TestCase):
    def test_bge_can_be_enabled_while_local_parser_stays_in_demo(self):
        previous_mode, previous_rag_mode = providers.MODE, providers.RAG_MODE
        try:
            providers.MODE = "demo"
            providers.RAG_MODE = "bge"
            with patch("app.providers.embed", return_value="[0.0]" * 1024) as embed, \
                 patch("app.providers.tx", return_value=nullcontext(object())), \
                 patch("app.db.run") as run:
                providers.index_knowledge("tenant-a", "rule-a", "synthetic rule")
            embed.assert_called_once_with("synthetic rule")
            run.assert_called_once()
            self.assertEqual(providers.MODE, "demo")
        finally:
            providers.MODE, providers.RAG_MODE = previous_mode, previous_rag_mode


if __name__ == "__main__":
    unittest.main()

"""El esquema de prompts no debe ignorar en silencio ninguna clave de prompts.yaml.

El 7 dic el editor final no corrió porque `orchestration.edition_editor` no estaba
en el esquema y Pydantic (extra="ignore") lo descartó sin avisar.
"""
import unittest

import yaml

from agents.config.prompts import unknown_prompt_keys


class PromptSchemaKeysTest(unittest.TestCase):
    def test_prompts_yaml_sin_claves_desconocidas(self):
        with open("config/prompts.yaml", encoding="utf-8") as f:
            raw = yaml.safe_load(f)
        self.assertEqual(unknown_prompt_keys(raw), [])

    def test_detecta_clave_nueva(self):
        raw = {"orchestration": {"prompt_inventado": "x"}, "analysis": {"news": {"otra": "y"}}}
        self.assertIn("orchestration.prompt_inventado", unknown_prompt_keys(raw))
        self.assertIn("analysis.news.otra", unknown_prompt_keys(raw))


if __name__ == "__main__":
    unittest.main()

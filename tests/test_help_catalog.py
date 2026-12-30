"""The public command directory and Discord embed limits must stay in sync."""
import ast
import re
import unittest
from pathlib import Path
from unittest import mock

from Game import help_pages, emojis


class HelpCatalogTests(unittest.TestCase):
    def check_limits(self, embed):
        self.assertLessEqual(len(embed),6000)
        self.assertLessEqual(len(embed.title or ""),256)
        self.assertLessEqual(len(embed.description or ""),4096)
        self.assertLessEqual(len(embed.fields),25)
        for field in embed.fields:
            self.assertLessEqual(len(field.name),256)
            self.assertLessEqual(len(field.value),1024)

    def test_all_embeds_fit_discord_limits(self):
        for url in ("","https://example.invalid"):
            for topic in help_pages._catalog()["topics"]:
                for embed in help_pages.build_help_messages(topic,support_url=url):
                    self.check_limits(embed)
        for page in help_pages.build_command_pages():
            self.check_limits(page)

    def test_aliases_and_dynamic_tokens(self):
        catalog=help_pages._catalog()
        for alias,topic in catalog["aliases"].items():
            self.assertEqual([e.to_dict() for e in help_pages.build_help_messages(alias)],
                             [e.to_dict() for e in help_pages.build_help_messages(topic)])
        before=help_pages.build_help_messages("support")
        with_url=help_pages.build_help_messages("support",support_url="https://example.invalid")
        self.assertEqual(len(with_url[0].fields),len(before[0].fields)+1)
        with mock.patch.object(emojis,"TRAINEES_EMOJI","SYNTHETIC_EMOJI"):
            embeds=help_pages.build_help_messages()
            self.assertIn("SYNTHETIC_EMOJI",str(embeds[0].to_dict()))
        self.assertIsInstance(help_pages.build_help_messages("this-is-not-a-topic")[0],str)

    def test_directory_references_all_registered_top_level_commands(self):
        source=Path(__file__).resolve().parents[1]/"Discord Bot"/"bot.py"
        tree=ast.parse(source.read_text(encoding="utf8"))
        registered=set()
        for node in tree.body:
            if isinstance(node,ast.AsyncFunctionDef):
                for decorator in node.decorator_list:
                    if (isinstance(decorator,ast.Call) and isinstance(decorator.func,ast.Attribute)
                        and decorator.func.attr in {"command","group"}
                        and isinstance(decorator.func.value,ast.Name) and decorator.func.value.id=="bot"):
                        registered.add(next((k.value.value for k in decorator.keywords
                            if k.arg=="name" and isinstance(k.value,ast.Constant)),node.name))
        documented=set(re.findall(r"!([a-z][a-z0-9_]*)",
                                   " ".join(page.description for page in help_pages.build_command_pages())))
        self.assertEqual(registered,documented)

"""Every supported card reaches the engine that runs on it, everywhere Scout chooses one."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "frontend"), str(SOURCE)]

import build
import pgn68
import pgn_engine
from pgn_cards import engine_architecture, engine_for_capability

CARDS = {"RTX 2060": (7, 5, 75), "RTX 3090": (8, 6, 86), "RTX 4070": (8, 9, 86), "RTX 5090": (12, 0, 120)}


def device(major, minor):
    return dict(index=0, model="UNIT TEST GPU", uuid="GPU-11111111-2222-3333-4444-555555555555",
                cc_major=major, cc_minor=minor, vram_bytes=8 << 30)


class Cards(unittest.TestCase):
    def test_each_card_has_one_engine(self):
        for name, (major, minor, engine) in CARDS.items():
            with self.subTest(card=name):
                card = device(major, minor)
                self.assertEqual(engine_architecture(card), engine)
                self.assertEqual(engine_for_capability(f"{major}.{minor}"), engine)
                self.assertIs(pgn68.select_gpu([card], 0)[0], card)

    def test_other_cards_are_refused_with_the_list(self):
        for major, minor in ((6, 1), (7, 0), (8, 0), (9, 0)):
            with self.subTest(capability=(major, minor)), self.assertRaisesRegex(RuntimeError, "RTX 20, GTX 16"):
                pgn68.select_gpu([device(major, minor)], 0)
        for saved in ("6.1", "", None, "8", "8.6.1"):
            self.assertIsNone(engine_for_capability(saved))

    def test_search_profiles_ask_for_the_engine_of_the_card(self):
        for name, (major, minor, engine) in CARDS.items():
            asked = []

            class Api:
                @staticmethod
                def resolve_worker(explicit, architecture, profile):
                    asked.append(architecture)
                    return Path(f"{architecture}-{profile}")

            def metadata(path):
                return dict(image_sha256="A", build_arch=engine, profile_k=int(path.name.split("-")[1]))

            args = type("Args", (), dict(worker=None, profile="auto"))
            with self.subTest(card=name), patch.object(pgn_engine, "module_metadata", metadata):
                profiles = pgn_engine.profile_candidates(args, device(major, minor), Api)
                self.assertEqual([k for k, _ in profiles], [64, 32, 16, 8])
                self.assertEqual(set(asked), {f"sm{engine}"})

    def test_the_compact_sieve_is_made_in_a_copy(self):
        names = ("search_worker.cu", "segmented_sieve.cuh", "search_pipeline.cuh")
        before = [(build.NATIVE / name).read_bytes() for name in names]
        with tempfile.TemporaryDirectory() as folder, patch.object(build, "ROOT", Path(folder)):
            stage = build.compact_source(build.NATIVE)
            for name, original in zip(names, before):
                self.assertNotEqual((stage / name).read_bytes(), original)
                self.assertEqual((build.NATIVE / name).read_bytes(), original)
            self.assertIn(b"SharedBudget = 64u << 10", (stage / "search_worker.cu").read_bytes())


if __name__ == "__main__":
    unittest.main()

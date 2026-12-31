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
from pgn_cards import (capability_line, engine_architecture, engine_for_capability, engine_name, join_inventories,
                       lease_name)
from pgn_owned import GpuLease
from pgn_idle_device import IdleCardProbe

CARDS = {"RX 7900 XT": (0, 0, "opencl"), "RTX 2060": (7, 5, "sm75"), "RTX 3090": (8, 6, "sm86"),
         "RTX 4070": (8, 9, "sm86"), "RTX 5090": (12, 0, "sm120")}
UUID = "11111111-2222-3333-4444-555555555555"


def device(major, minor, **changes):
    card = dict(index=0, model="UNIT TEST GPU", uuid="GPU-" + UUID, cc_major=major, cc_minor=minor, vram_bytes=8 << 30)
    return dict(card, uuid="OPENCL-PCI-0000:0b:00.0" if major == 0 else card["uuid"]) | changes


class Cards(unittest.TestCase):
    def test_each_card_has_one_engine(self):
        for name, (major, minor, engine) in CARDS.items():
            with self.subTest(card=name):
                card = device(major, minor)
                self.assertEqual(engine_name(engine_architecture(card)), engine)
                self.assertEqual(engine_for_capability(f"{major}.{minor}"), engine)
                chosen, environment = pgn68.select_gpu([card], 0)
                self.assertIs(chosen, card)
                shown = {name: environment.get(name) for name in ("CUDA_VISIBLE_DEVICES", "SCOUT_OPENCL_CARD")}
                self.assertIn(card["uuid"], shown.values())
                self.assertEqual("SCOUT_OPENCL_CARD" in environment, major == 0)
                self.assertEqual(capability_line(card), "Engine: OpenCL" if major == 0 else f"CUDA capability: {major}.{minor}")

    def test_other_cards_are_refused_with_the_list(self):
        for major, minor in ((6, 1), (7, 0), (8, 0), (9, 0)):
            with self.subTest(capability=(major, minor)), self.assertRaisesRegex(RuntimeError, "RTX 30, RTX 20, GTX 16, GTX 10"):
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
                return dict(image_sha256="A", build_arch=engine_architecture(device(major, minor)), profile_k=int(path.name.split("-")[1]))

            args = type("Args", (), dict(worker=None, profile="auto"))
            with self.subTest(card=name), patch.object(pgn_engine, "module_metadata", metadata):
                profiles = pgn_engine.profile_candidates(args, device(major, minor), Api)
                self.assertEqual([k for k, _ in profiles], [64] if engine == "opencl" else [64, 32, 16, 8])
                self.assertEqual(set(asked), {engine})

    def test_an_ambiguous_identity_is_refused(self):
        for card in (device(8, 6, uuid="OPENCL-UUID-" + UUID), device(0, 0, uuid="GPU-" + UUID), device(0, 0, uuid="")):
            with self.subTest(uuid=card["uuid"]), self.assertRaisesRegex(RuntimeError, "ambiguous"):
                pgn68.select_gpu([card], 0)

    def test_every_engine_adds_its_cards_to_one_list(self):
        rtx, gtx = device(8, 6), device(6, 1, index=1, uuid="GPU-" + UUID.replace("1", "a"))
        same = device(0, 0, uuid=gtx["uuid"].replace("GPU-", "OPENCL-UUID-"))
        radeon = device(0, 0, index=1)
        info, cards = join_inventories([({"driver_version": 12080}, [rtx, gtx]), ({}, [same, radeon])])
        self.assertEqual([(card["index"], card["uuid"]) for card in cards],
                         [(0, rtx["uuid"]), (1, same["uuid"]), (2, radeon["uuid"])])
        self.assertEqual(info["driver_version"], 12080)
        self.assertEqual(info["devices"], cards)

    def test_a_card_given_to_opencl_keeps_its_place_in_the_list(self):
        gtx, rtx = device(6, 1), device(8, 6, index=1, uuid="GPU-" + UUID.replace("1", "a"))
        same = device(0, 0, uuid=gtx["uuid"].replace("GPU-", "OPENCL-UUID-"))
        cards = join_inventories([({}, [gtx, rtx]), ({}, [same])])[1]
        self.assertEqual([(card["index"], card["uuid"]) for card in cards], [(0, same["uuid"]), (1, rtx["uuid"])])

    def test_a_radeon_named_by_its_slot_gets_a_lease_file(self):
        self.assertEqual(lease_name("OPENCL-PCI-0000:0b:00.0"), "OPENCL-PCI-0000-0b-00-0")
        self.assertEqual(lease_name("GPU-" + UUID), "GPU-" + UUID)
        with tempfile.TemporaryDirectory() as folder:
            lease = GpuLease("OPENCL-PCI-0000:0b:00.0", registry_root=folder)
            self.assertEqual(lease.registry.name, "OPENCL-PCI-0000-0b-00-0.json")
            self.assertEqual(lease.uuid, "OPENCL-PCI-0000:0b:00.0")
        with self.assertRaisesRegex(ValueError, "Invalid GPU lease identity"):
            GpuLease("GPU-../x")

    def test_the_opencl_engine_has_one_profile(self):
        class Arguments:
            worker, profile = None, "32"
        with self.assertRaisesRegex(RuntimeError, "one profile"):
            pgn_engine.profile_candidates(Arguments, device(0, 0), pgn68)

    def test_a_computer_without_nvidia_driver_still_shows_its_radeon(self):
        missing = RuntimeError("no CUDA driver")
        self.assertEqual([card["uuid"] for card in join_inventories([missing, ({}, [device(0, 0)])])[1]],
                         ["OPENCL-PCI-0000:0b:00.0"])
        with self.assertRaisesRegex(RuntimeError, "no CUDA driver"):
            join_inventories([missing, ({}, [])])

    def test_idle_waits_for_every_engine(self):
        class Probe:
            answers = {"cuda": [None, ({}, [device(8, 6)])], "opencl": [({}, [device(0, 0)])] * 2}

            def __init__(self, command, **options):
                self.waiting, self.error = list(self.answers[command[0]]), None

            def poll(self):
                return self.waiting.pop(0)

        with patch("pgn_idle_device.IdleDeviceProbe", Probe):
            probe = IdleCardProbe(["cuda", "opencl"])
            self.assertIsNone(probe.poll())
            self.assertEqual([card["index"] for card in probe.poll()[1]], [0, 1])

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

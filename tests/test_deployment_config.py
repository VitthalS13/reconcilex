import copy
import unittest

from tools.verify_deployment import isolated_config


class DeploymentConfigTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "name": "existing",
            "services": {
                "db": {"environment": {"POSTGRES_DB": "reconcilex"},
                       "healthcheck": {"test": ["CMD-SHELL", "original"]},
                       "volumes": [{"type": "volume", "source": "studio_pgdata", "target": "/data"}]},
                "api": {"environment": {}, "ports": [{"published": "18001"}]},
                "worker": {"environment": {}},
            },
            "volumes": {"studio_pgdata": {"name": "existing_studio_pgdata"}},
            "networks": {"default": {"name": "existing_default"}},
        }

    def test_isolated_resources(self):
        config = isolated_config(copy.deepcopy(self.config), "rx-verify-test")
        self.assertEqual(config["volumes"], {"studio_pgdata": {}})
        self.assertEqual(config["networks"], {"default": {}})
        self.assertNotIn("ports", config["services"]["api"])
        self.assertEqual(config["services"]["db"]["environment"]["POSTGRES_DB"], "reconcilex_deploycheck")
        self.assertEqual(config["services"]["api"]["image"], "rx-verify-test:local")

    def test_reject_external_resources_and_bind_mounts(self):
        for change in ("volume", "network", "bind", "privileged"):
            config = copy.deepcopy(self.config)
            if change == "volume": config["volumes"]["studio_pgdata"]["external"] = True
            if change == "network": config["networks"]["default"]["external"] = True
            if change == "bind": config["services"]["api"]["volumes"] = [{"type": "bind", "source": "/"}]
            if change == "privileged": config["services"]["api"]["privileged"] = True
            with self.subTest(change=change), self.assertRaises(ValueError):
                isolated_config(config, "rx-verify-test")

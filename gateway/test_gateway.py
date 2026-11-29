import asyncio
import unittest

import httpx

import gateway
from gateway import GatewayState


def run(coro):
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(coro)


class GatewayContractTests(unittest.TestCase):
    def setUp(self):
        self.state = GatewayState()

    def test_initial_state_matches_controller_contract(self):
        self.assertEqual(self.state.payload(), {"mode": "normal", "backends": {"app1": {"enabled": True, "weight": 100}, "app2": {"enabled": True, "weight": 100}, "app3": {"enabled": True, "weight": 100}}})

    def test_disable_is_idempotent_and_removes_backend_from_routing(self):
        run(self.state.update_backend("app2", "disable", {}, "/admin/backends/app2/disable"))
        run(self.state.update_backend("app2", "disable", {}, "/admin/backends/app2/disable"))
        selected = [run(self.state.choose()) for _ in range(20)]
        self.assertNotIn("app2", selected)
        self.assertEqual(self.state.payload()["backends"]["app2"], {"enabled": False, "weight": 100})

    def test_weight_zero_removes_backend_and_command_is_recorded(self):
        run(self.state.update_backend("app3", "weight", {"weight": 0}, "/admin/backends/app3/weight"))
        selected = [run(self.state.choose()) for _ in range(20)]
        self.assertNotIn("app3", selected)
        self.assertEqual(self.state.calls[-1]["body"], {"weight": 0})

    def test_weighted_selection_uses_the_configured_ratio(self):
        run(self.state.update_backend("app2", "weight", {"weight": 25}, "/admin/backends/app2/weight"))
        selected = [run(self.state.choose()) for _ in range(225)]
        self.assertEqual(selected.count("app1"), 100)
        self.assertEqual(selected.count("app2"), 25)
        self.assertEqual(selected.count("app3"), 100)

    def test_mode_command_is_idempotent_and_recorded(self):
        run(self.state.update_mode("emergency", "/admin/mode", {"mode": "emergency"}))
        run(self.state.update_mode("emergency", "/admin/mode", {"mode": "emergency"}))
        self.assertEqual(self.state.payload()["mode"], "emergency")
        self.assertEqual(len(self.state.calls), 2)



class FailoverTests(unittest.TestCase):
    """A dead backend must not fail the request while another backend is up."""

    def test_dead_backend_fails_over_even_during_its_turn(self):
        class Query:
            def multi_items(self):
                return [("ms", "1")]

        class Req:
            query_params = Query()

        class Client:
            def __init__(self, *a, **k): ...
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def get(self, url, params=None):
                if "8002" in url or "app2" in url:
                    raise httpx.ConnectError("app2 is dead")
                return httpx.Response(200, json={"server": url})

        async def always_app2():  # the weighted pool hands out the same backend many times in a row
            return "app2"

        old_client, old_choose = gateway.httpx.AsyncClient, gateway.state.choose
        gateway.httpx.AsyncClient, gateway.state.choose = Client, always_app2
        try:
            response = run(gateway._forward(Req(), critical=False))
        finally:
            gateway.httpx.AsyncClient, gateway.state.choose = old_client, old_choose
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(gateway.limiter.limits["app2"], 15, places=2)  # only the dead backend's limit was cut
        self.assertAlmostEqual(gateway.limiter.limits["app1"], 30, places=2)

if __name__ == "__main__":
    unittest.main(verbosity=2)

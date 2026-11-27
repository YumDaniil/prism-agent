def test_capability_catalog_lists_the_core_modes_and_exact_allowlists():
    from prism_cli.main import register_prism_gateway_handlers
    from prism_modes.registry import production_mode_definitions
    from tui_gateway import server

    register_prism_gateway_handlers(server)
    handler = server._methods.get("prism.capabilities.list")
    assert callable(handler)

    response = handler(1, {})
    payload = response["result"]
    actual = {
        mode["mode_id"]: set(mode["capabilities"])
        for mode in payload["modes"]
    }
    expected = {
        definition.id.value: {capability.value for capability in definition.allowed_capabilities}
        for definition in production_mode_definitions()
    }

    assert actual == expected
    assert len(actual) == 5

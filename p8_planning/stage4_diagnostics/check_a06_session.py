"""Replay decoded A06 control events in-process without network or Flutter."""

import argparse
import asyncio
from shutil import rmtree

import msgpack
from flet.controls.base_control import BaseControl
from flet.messaging.connection import Connection
from flet.messaging.protocol import Message, MessageAction, configure_encode_object_for_msgpack
from flet.messaging.session import Session
from flet.pubsub.pubsub_hub import PubSubHub

import test_ui

encode = configure_encode_object_for_msgpack(BaseControl)


class ProbeConnection(Connection):
    def __init__(self) -> None:
        super().__init__()
        self.loop = asyncio.get_running_loop()
        self.pubsubhub = PubSubHub(loop=self.loop)
        self.actions: list[MessageAction] = []

    def send_message(self, message: Message) -> None:
        # Flet's encoder takes snapshots used by subsequent control diffs.
        msgpack.packb([message.action.value, message.body], default=encode)
        self.actions.append(message.action)


async def check_login(expected_route: str) -> None:
    connection = ProbeConnection()
    session = Session(connection)
    app = None
    try:
        msgpack.packb(session.get_page_patch(), default=encode)
        await test_ui.login_main(session.page)
        app = test_ui.CURRENT_APP
        assert app is not None
        assert app.current_route.name == "login"
        controls = {control.key: control for control in session.index.values()}

        email = "test@example.com"
        password = "password123"
        for key, value in (("login_email", email), ("login_password", password)):
            control = controls[key]
            session.apply_patch(control._i, {"value": value})
            await session.dispatch_event(control._i, "change", value)

        assert (app.auth_email, app.auth_password) == (email, password)
        await session.dispatch_event(controls["login_submit"]._i, "click", None)
        assert ("login", email, password) in app.runtime.api.calls
        assert app.current_route.name == expected_route, app.current_route.name
        expected_key = {"home": "home_start_training", "consent": "consent_accept"}[expected_route]
        assert any(control.key == expected_key for control in session.index.values())
        assert MessageAction.SESSION_CRASHED not in connection.actions
        print(f"PASS: Flet Session properties/events -> login handler -> FakeApi -> {expected_route}")
    finally:
        session.close()
        if app is not None:
            rmtree(app.runtime.local.root.parent)


async def check_clarification() -> None:
    connection = ProbeConnection()
    session = Session(connection)
    app = None
    try:
        msgpack.packb(session.get_page_patch(), default=encode)
        await test_ui.clarification_main(session.page)
        app = test_ui.CURRENT_APP
        assert app is not None
        skip = next(control for control in session.index.values() if control.key == "clarification_skip")
        await session.dispatch_event(skip._i, "click", None)
        assert any(
            getattr(control, "value", None) == "Пропустить уточнение?"
            for control in session.index.values()
        )
        assert not any(call[0] == "skip_item" for call in app.runtime.api.calls)
        confirm = next(control for control in session.index.values() if control.key == "confirm_ok")
        await session.dispatch_event(confirm._i, "click", None)
        assert sum(call[0] == "skip_item" for call in app.runtime.api.calls) == 1
        assert MessageAction.SESSION_CRASHED not in connection.actions
        print("PASS: Flet Session click events -> clarification confirmation -> one FakeApi.skip_item")
    finally:
        session.close()
        if app is not None:
            rmtree(app.runtime.local.root.parent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=["consent", "home", "clarification"])
    scenario = parser.parse_args().scenario
    if scenario == "clarification":
        asyncio.run(check_clarification())
    else:
        asyncio.run(check_login(scenario))

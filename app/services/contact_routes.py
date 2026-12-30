"""Routes to contacts, between the radio's contact table and the database.

A send uses the route the radio holds, and Meshloom writes the stored one there before each
send. Whatever the radio learns or loses on its own must reach the database first, or the next
send undoes it.
"""

import logging
from typing import Any

from meshcore import EventType

from app.auth.ws_events import WsEvent
from app.models import Contact
from app.radio import RadioDisconnectedError
from app.repository import ContactRepository
from app.services.radio_ingest_gate import ingest_allowed
from app.services.radio_runtime import radio_runtime

logger = logging.getLogger(__name__)

# Contacts whose route was taken off the radio for one flooded send, and is not known to be back:
# the link can be lost in between. Lowercase public keys.
routes_off_radio: set[str] = set()


async def read_radio_route(mc, public_key: str) -> tuple[str, int, int] | None:
    """The ``(path, hops, hash mode)`` the radio holds for a contact, None without one."""
    answer = await mc.commands.get_contact_by_key(bytes.fromhex(public_key))
    if answer is None or answer.type != EventType.NEXT_CONTACT:
        return None
    held = answer.payload
    if not isinstance(held, dict) or held.get("out_path_len", -1) < 0:
        return None
    # A contact list still streaming answers with the same event, for any contact.
    if str(held.get("public_key", "")).lower() != public_key.lower():
        logger.debug("The radio answered with another contact than %s", public_key[:12])
        return None
    return held.get("out_path", ""), held["out_path_len"], held.get("out_path_hash_mode", 0)


async def store_learnt_route(
    contact: Contact,
    path: str,
    path_len: int,
    path_hash_mode: int | None,
    *,
    updated_at: int | None = None,
) -> Contact:
    """Store a route the radio just learnt, then tell the radio proxy; the contact as stored."""
    from app.radio_proxy.manager import radio_proxy_manager

    await ContactRepository.update_direct_path(
        contact.public_key, path, path_len, path_hash_mode, updated_at=updated_at
    )
    stored = await ContactRepository.get_by_key(contact.public_key) or contact
    radio_proxy_manager.notify_path_learned(
        contact.public_key, changed=stored.direct_route != contact.direct_route
    )
    return stored


async def read_back_learnt_route(contact: Contact) -> None:
    """Copy the route the radio just learnt to the database.

    For a radio that does not give its private key: the RF path packet cannot be read, and the
    radio only says that the route changed. Nothing is transmitted. It waits for the radio lock:
    run it in its own task, never in a meshcore callback.
    """
    from app.websocket import broadcast_event

    try:
        async with radio_runtime.radio_operation("read_back_learnt_route") as mc:
            # The wait for the lock can outlast the connection.
            if not ingest_allowed():
                return
            route = await read_radio_route(mc, contact.public_key)
            if route is None:
                logger.debug("The radio gave no route to %s", contact.public_key[:12])
                return
            stored = await store_learnt_route(contact, *route)
    except RadioDisconnectedError:
        logger.debug("Radio gone before the route to %s was read", contact.public_key[:12])
        return
    broadcast_event(WsEvent.CONTACT, stored.model_dump())


async def restore_routes(mc, radio_contacts: dict[str, dict[str, Any]]) -> None:
    """Put back the routes a lost link left off the radio (``routes_off_radio``).

    ``radio_contacts`` is the radio's own list, about to be copied to the database: a route
    missing there only because of us is filled in, so the stored one survives the copy.
    """
    for key in list(routes_off_radio):
        held = radio_contacts.get(key)
        contact = await ContactRepository.get_by_key(key)
        if (
            held is None
            or held.get("out_path_len", -1) >= 0
            or contact is None
            or contact.effective_route_source == "flood"
        ):
            routes_off_radio.discard(key)
            continue
        held.update(
            out_path=contact.direct_path or "",
            out_path_len=contact.direct_path_len,
            out_path_hash_mode=contact.direct_path_hash_mode,
        )
        try:
            result = await mc.commands.add_contact(contact.to_radio_dict())
        except Exception:
            logger.warning("Could not restore the path to %s", key[:12], exc_info=True)
            continue
        if result is None or result.type == EventType.ERROR:
            logger.warning("Could not restore the path to %s", key[:12])
            continue
        routes_off_radio.discard(key)

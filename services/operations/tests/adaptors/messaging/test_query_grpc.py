"""Verify query envelopes, caller authority and reply mapping at the private gRPC boundary."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import grpc
import pytest

from operations.adaptors.generated.cafe.requests.v1.contexts.preparation import (
    preparation_requests_pb2 as wire,
)
from operations.adaptors.messaging.query_grpc import handler, server
from operations.adaptors.messaging.rabbitmq_request_registry import RabbitMQRequestRegistry
from operations.foundation.domain import Rejection


REQUEST_ID = "00000000-0000-4000-8000-000000000001"
TICKET_ID = "00000000-0000-4000-8000-000000000002"


class Abort(Exception):
    """Capture the status and details that gRPC sends when a handler aborts."""

    def __init__(self, code: grpc.StatusCode, details: str) -> None:
        self.code = code
        self.details = details
        super().__init__(details)


def call_context(
    identities: tuple[bytes, ...] = (b"cafe-api",),
    metadata: tuple[tuple[str, str | bytes], ...] = (("x-request-id", REQUEST_ID),),
) -> Mock:
    def abort(code: grpc.StatusCode, details: str) -> None:
        raise Abort(code, details)

    context = Mock(spec=grpc.ServicerContext)
    context.auth_context.return_value = {"x509_subject_alternative_name": identities}
    context.invocation_metadata.return_value = metadata
    context.abort.side_effect = abort
    return context


def query_body() -> bytes:
    request = wire.Request()
    request.query.get_ticket.id = TICKET_ID
    return request.query.get_ticket.SerializeToString()


def test_forwards_the_typed_query_and_serialises_only_its_response() -> None:
    registry = RabbitMQRequestRegistry("preparation")
    reply = wire.Reply()
    reply.ticket.version = 7
    reply.ticket.state.id = TICKET_ID
    with patch.object(registry, "handle", return_value=reply) as handle:
        result = handler(registry, "get_ticket", "ticket")(
            query_body(),
            call_context(metadata=(("trace-id", "trace"), ("x-request-id", REQUEST_ID))),
        )
    request = handle.call_args.args[0]
    assert isinstance(request, wire.Request)
    assert (request.contract_version, request.context, request.request_id) == (1, "preparation", REQUEST_ID)
    assert request.query.get_ticket.id == TICKET_ID
    assert result == reply.ticket.SerializeToString()


@pytest.mark.parametrize(
    ("identities", "metadata", "status"),
    [
        ((b"operations",), (("x-request-id", REQUEST_ID),), grpc.StatusCode.PERMISSION_DENIED),
        ((b"cafe-api",), (), grpc.StatusCode.INVALID_ARGUMENT),
        ((b"cafe-api",), (("x-request-id", REQUEST_ID),) * 2, grpc.StatusCode.INVALID_ARGUMENT),
        ((b"cafe-api",), (("x-request-id", b"binary"),), grpc.StatusCode.INVALID_ARGUMENT),
    ],
)
def test_validates_peer_identity_and_one_text_request_id_before_dispatch(
    identities: tuple[bytes, ...], metadata: tuple[tuple[str, str | bytes], ...], status: grpc.StatusCode
) -> None:
    registry = RabbitMQRequestRegistry("preparation")
    with patch.object(registry, "handle") as handle, pytest.raises(Abort) as caught:
        handler(registry, "get_ticket", "ticket")(query_body(), call_context(identities, metadata))
    assert caught.value.code == status
    handle.assert_not_called()


def test_refuses_malformed_protobuf_and_redacts_registry_validation_failures() -> None:
    registry = RabbitMQRequestRegistry("preparation")
    read = handler(registry, "get_ticket", "ticket")
    with patch.object(registry, "handle") as handle, pytest.raises(Abort) as caught:
        read(b"\x0a", call_context())
    handle.assert_not_called()
    assert (caught.value.code, caught.value.details) == (grpc.StatusCode.INVALID_ARGUMENT, "invalid_request")

    for error in (ValueError("private details"), Rejection("invalid_request", "private details")):
        with patch.object(registry, "handle", side_effect=error), pytest.raises(Abort) as caught:
            read(query_body(), call_context())
        assert (caught.value.code, caught.value.details) == (
            grpc.StatusCode.INVALID_ARGUMENT,
            "invalid_request",
        )


@pytest.mark.parametrize(
    ("error_code", "status", "details"),
    [
        ("not_found", grpc.StatusCode.NOT_FOUND, "Ticket is missing"),
        ("temporarily_unavailable", grpc.StatusCode.UNAVAILABLE, "temporarily_unavailable"),
        (None, grpc.StatusCode.INTERNAL, "invalid query response binding"),
    ],
)
def test_maps_owner_errors_and_refuses_a_reply_without_its_bound_response(
    error_code: str | None, status: grpc.StatusCode, details: str
) -> None:
    registry = RabbitMQRequestRegistry("preparation")
    reply = wire.Reply()
    if error_code is not None:
        reply.error.code = error_code
        reply.error.message = "Ticket is missing"
    with patch.object(registry, "handle", return_value=reply), pytest.raises(Abort) as caught:
        handler(registry, "get_ticket", "ticket")(query_body(), call_context())
    assert (caught.value.code, caught.value.details) == (status, details)


def test_listens_with_mutual_tls_and_only_registers_owner_query_methods() -> None:
    preparation = RabbitMQRequestRegistry("preparation")
    collection = RabbitMQRequestRegistry("collection")
    credentials = Mock(spec=grpc.ServerCredentials)
    listener = Mock(spec=grpc.Server)
    address = "127.0.0.1:0"
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        patch.object(grpc, "server", return_value=listener) as make_server,
        patch.object(grpc, "ssl_server_credentials", return_value=credentials) as make_credentials,
    ):
        assert server(executor, address, b"ca", b"certificate", b"key", preparation, collection) is listener
        make_server.assert_called_once_with(executor, options=[("grpc.max_receive_message_length", 65536)])
    make_credentials.assert_called_once_with([(b"key", b"certificate")], b"ca", require_client_auth=True)
    listener.add_secure_port.assert_called_once_with(address, credentials)
    listener.add_insecure_port.assert_not_called()

    preparation_handler, collection_handler = (
        call.args[0][0] for call in listener.add_generic_rpc_handlers.call_args_list
    )
    for registered, service, accepted in (
        (preparation_handler, "cafe.preparation.queries.v1.PreparationQueries", ("GetTicket", "ListTickets")),
        (collection_handler, "cafe.collection.queries.v1.CollectionQueries", ("GetPickup", "ListPickups")),
    ):
        for name in accepted:
            method = registered.service(Mock(method=f"/{service}/{name}"))
            assert (
                method.unary_unary is not None
                and not method.request_streaming
                and not method.response_streaming
            )
        assert registered.service(Mock(method=f"/{service}/Create")) is None

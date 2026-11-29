"""Private typed gRPC queries through the same owner registry as RabbitMQ."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import grpc
from google.protobuf.message import DecodeError

from operations.adaptors.generated.query_grpc import METHODS
from operations.adaptors.generated.request_registry import REQUEST_TYPES
from operations.adaptors.messaging.rabbitmq_request_registry import RabbitMQRequestRegistry
from operations.foundation.domain import Rejection


def handler(
    registry: RabbitMQRequestRegistry, query_field: str, response_field: str
) -> Callable[[bytes, grpc.ServicerContext], bytes]:
    def read(body: bytes, context: grpc.ServicerContext) -> bytes:
        identities = context.auth_context().get("x509_subject_alternative_name", ())
        if b"cafe-api" not in identities:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "unrecognised query caller")
        ids = [value for key, value in context.invocation_metadata() if key == "x-request-id"]
        if len(ids) != 1 or not isinstance(ids[0], str):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid_request")
        request = REQUEST_TYPES[registry.owner](contract_version=1, request_id=ids[0], context=registry.owner)
        try:
            getattr(request.query, query_field).ParseFromString(body)
            reply = registry.handle(request)
        except (ValueError, DecodeError, Rejection):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid_request")
        if reply.HasField("error"):
            if reply.error.code == "not_found":
                context.abort(grpc.StatusCode.NOT_FOUND, reply.error.message)
            context.abort(grpc.StatusCode.UNAVAILABLE, "temporarily_unavailable")
        if not reply.HasField(response_field):
            context.abort(grpc.StatusCode.INTERNAL, "invalid query response binding")
        return bytes(getattr(reply, response_field).SerializeToString())

    return read


def server(
    executor: ThreadPoolExecutor,
    address: str,
    ca: bytes,
    certificate: bytes,
    key: bytes,
    *registries: RabbitMQRequestRegistry,
) -> grpc.Server:
    listener = grpc.server(executor, options=[("grpc.max_receive_message_length", 65536)])
    for registry in registries:
        bindings = METHODS[registry.owner]
        service, _, _ = next(iter(bindings)).lstrip("/").partition("/")
        methods = {
            path.rsplit("/", 1)[1]: grpc.unary_unary_rpc_method_handler(handler(registry, query, response))
            for path, (query, response) in bindings.items()
        }
        listener.add_generic_rpc_handlers((grpc.method_handlers_generic_handler(service, methods),))
    credentials = grpc.ssl_server_credentials([(key, certificate)], ca, require_client_auth=True)
    listener.add_secure_port(address, credentials)
    return listener

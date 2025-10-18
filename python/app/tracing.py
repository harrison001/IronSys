"""
OpenTelemetry Tracing Configuration
Distributed tracing for IronSys
"""
import logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.resources import Resource, SERVICE_NAME
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
from opentelemetry.instrumentation.kafka import KafkaInstrumentor

logger = logging.getLogger(__name__)


def setup_tracing(
    service_name: str = "ironsys-api",
    otlp_endpoint: str = "http://localhost:4317",
    enable_console_export: bool = False,
):
    """
    Setup OpenTelemetry tracing

    Args:
        service_name: Name of the service
        otlp_endpoint: OTLP collector endpoint
        enable_console_export: Enable console exporter for debugging
    """
    # Create resource with service name
    resource = Resource(attributes={
        SERVICE_NAME: service_name
    })

    # Setup tracer provider
    provider = TracerProvider(resource=resource)

    # Add OTLP exporter
    try:
        otlp_exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
        logger.info(f"OTLP exporter configured: {otlp_endpoint}")
    except Exception as e:
        logger.warning(f"Failed to setup OTLP exporter: {e}")

    # Add console exporter for debugging
    if enable_console_export:
        console_exporter = ConsoleSpanExporter()
        provider.add_span_processor(BatchSpanProcessor(console_exporter))
        logger.info("Console exporter enabled")

    # Set the tracer provider
    trace.set_tracer_provider(provider)

    logger.info(f"OpenTelemetry tracing initialized for service: {service_name}")


def instrument_app(app):
    """
    Instrument FastAPI application and libraries

    Args:
        app: FastAPI application instance
    """
    # Instrument FastAPI
    FastAPIInstrumentor.instrument_app(app)
    logger.info("FastAPI instrumentation enabled")

    # Instrument Redis
    try:
        RedisInstrumentor().instrument()
        logger.info("Redis instrumentation enabled")
    except Exception as e:
        logger.warning(f"Redis instrumentation failed: {e}")

    # Instrument AsyncPG
    try:
        AsyncPGInstrumentor().instrument()
        logger.info("AsyncPG instrumentation enabled")
    except Exception as e:
        logger.warning(f"AsyncPG instrumentation failed: {e}")

    # Instrument Kafka
    try:
        KafkaInstrumentor().instrument()
        logger.info("Kafka instrumentation enabled")
    except Exception as e:
        logger.warning(f"Kafka instrumentation failed: {e}")


def get_tracer(name: str = "ironsys"):
    """
    Get a tracer instance

    Args:
        name: Tracer name

    Returns:
        Tracer instance
    """
    return trace.get_tracer(name)


# Custom span decorator
def traced(span_name: str = None):
    """
    Decorator to add tracing to a function

    Args:
        span_name: Name of the span (defaults to function name)

    Example:
        @traced("my_function")
        async def my_function():
            pass
    """
    def decorator(func):
        import functools

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            tracer = get_tracer()
            name = span_name or func.__name__

            with tracer.start_as_current_span(name) as span:
                # Add function attributes
                span.set_attribute("function.name", func.__name__)
                span.set_attribute("function.module", func.__module__)

                try:
                    result = await func(*args, **kwargs)
                    span.set_attribute("status", "success")
                    return result
                except Exception as e:
                    span.set_attribute("status", "error")
                    span.set_attribute("error.type", type(e).__name__)
                    span.set_attribute("error.message", str(e))
                    span.record_exception(e)
                    raise

        return wrapper
    return decorator

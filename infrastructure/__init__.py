"""
FilterMate Infrastructure Module.

Cross-cutting concerns: configuration, caching, logging, utilities.
Resilience patterns: Circuit breaker, connection pooling.
"""

# Signal management utilities
from .signal_utils import (  # noqa: F401
    SignalBlocker,
    SignalBlockerGroup,
    SignalConnection,
    ConnectionManager,
    SafeSignalEmitter,
    block_signals,
    block_signals_group,
)

# State management

# Resilience patterns (v4.0.4 - restored from before_migration)
from .resilience import (  # noqa: F401
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitBreakerStats,
    CircuitOpenError,
    CircuitState,
    circuit_breakers,
    circuit_protected,
    get_postgresql_breaker,
    get_spatialite_breaker,
)

__all__ = [
    # Signal utils
    'SignalBlocker',
    'SignalBlockerGroup',
    'SignalConnection',
    'ConnectionManager',
    'SafeSignalEmitter',
    'block_signals',
    'block_signals_group',
    # State management
    # Resilience patterns
    'CircuitBreaker',
    'CircuitBreakerRegistry',
    'CircuitBreakerStats',
    'CircuitOpenError',
    'CircuitState',
    'circuit_breakers',
    'circuit_protected',
    'get_postgresql_breaker',
    'get_spatialite_breaker',
]

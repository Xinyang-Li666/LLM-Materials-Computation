"""Local, private configuration contracts and loading services."""

from .bootstrap import BootstrapResult, initialize_local_workspace
from .components import (
    ComponentBindingError,
    ExternalComponentBinding,
    ExternalComponentIdentity,
    validate_llm_matgen_binding,
)
from .diagnostics import ConfigDiagnosticReport, diagnose_local_config
from .knowledge import build_local_knowledge_backend
from .loader import ConfigLoadError, LoadedLocalConfig, load_local_config
from .models import (
    LlmMode,
    LocalConfig,
    ReasoningEffort,
    ResearchCollaborationMode,
    ResearchConfig,
    resolve_collaboration_mode,
)

__all__ = [
    "BootstrapResult",
    "ComponentBindingError",
    "ConfigDiagnosticReport",
    "ConfigLoadError",
    "ExternalComponentBinding",
    "ExternalComponentIdentity",
    "LoadedLocalConfig",
    "LlmMode",
    "LocalConfig",
    "ReasoningEffort",
    "ResearchCollaborationMode",
    "ResearchConfig",
    "diagnose_local_config",
    "initialize_local_workspace",
    "load_local_config",
    "resolve_collaboration_mode",
    "build_local_knowledge_backend",
    "validate_llm_matgen_binding",
]

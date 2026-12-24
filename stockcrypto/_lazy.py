"""Small stdlib-only helpers used to keep optional heavy imports lazy."""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any

_PROXIES: dict[str, "_LazyModule"] = {}


class _LazyModule:
    """Proxy that imports a third-party module only when it is first used.

    Attribute reads go to the real module. Attribute writes are mirrored to
    the real module when it is loaded and kept on the proxy, so monkeypatches
    such as ``sc.requests.get = fake`` behave like patches on the module.
    """

    def __init__(self, name: str) -> None:
        object.__setattr__(self, "_lazy_name", name)
        object.__setattr__(self, "_lazy_module", None)

    def _load(self) -> ModuleType:
        module = object.__getattribute__(self, "_lazy_module")
        if module is None:
            name = object.__getattribute__(self, "_lazy_name")
            module = importlib.import_module(name)
            object.__setattr__(self, "_lazy_module", module)
        return module

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_lazy_"):
            raise AttributeError(name)
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_lazy_"):
            object.__setattr__(self, name, value)
            return
        module = object.__getattribute__(self, "_lazy_module")
        if module is not None:
            setattr(module, name, value)
        object.__setattr__(self, name, value)

    def __delattr__(self, name: str) -> None:
        if name.startswith("_lazy_"):
            raise AttributeError(name)
        module = object.__getattribute__(self, "_lazy_module")
        if module is not None and hasattr(module, name):
            delattr(module, name)
        try:
            object.__delattr__(self, name)
        except AttributeError:
            if module is None:
                raise

    def __dir__(self) -> list[str]:
        names = set(object.__getattribute__(self, "__dict__"))
        module = object.__getattribute__(self, "_lazy_module")
        if module is not None:
            names.update(dir(module))
        return sorted(names)

    def __repr__(self) -> str:
        return f"<lazy module {object.__getattribute__(self, '_lazy_name')!r}>"


class _LazyAttribute:
    """Reference to an attribute on a module that is imported on first use.

    Used for classes such as ``rich.console.Console`` or constants such as
    ``rich.box``. Monkeypatching the importing module's global (for example
    ``app.Console = FakeConsole``) replaces this reference wholesale, just as it
    would replace an eagerly imported object.
    """

    def __init__(self, module: str, name: str) -> None:
        object.__setattr__(self, "_lazy_module_name", module)
        object.__setattr__(self, "_lazy_attr_name", name)

    def _resolve(self) -> Any:
        module = importlib.import_module(
            object.__getattribute__(self, "_lazy_module_name")
        )
        return getattr(module, object.__getattribute__(self, "_lazy_attr_name"))

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._resolve()(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_lazy_"):
            raise AttributeError(name)
        return getattr(self._resolve(), name)

    def __repr__(self) -> str:
        module = object.__getattribute__(self, "_lazy_module_name")
        attr = object.__getattribute__(self, "_lazy_attr_name")
        return f"<lazy attribute {module}.{attr}>"

    def __instancecheck__(self, instance: Any) -> bool:
        return isinstance(instance, self._resolve())

    def __subclasscheck__(self, subclass: type) -> bool:
        return issubclass(subclass, self._resolve())


def lazy_attribute(module: str, name: str) -> Any:
    """Return a lazy reference to ``module.name``."""
    return _LazyAttribute(module, name)


def lazy_module(name: str) -> ModuleType:
    """Return a shared lazy proxy for ``name``.

    Sharing one proxy per module keeps patches made through different modules
    (for example ``app.requests`` and ``providers.http.requests``) consistent.
    """
    proxy = _PROXIES.get(name)
    if proxy is None:
        proxy = _LazyModule(name)
        _PROXIES[name] = proxy
    return proxy  # type: ignore[return-value]

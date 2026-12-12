"""A callable's parameters, and checking arguments against their ordinary type hints.

Arguments come by name (a mapping) or in order (a list). Each parameter's value is validated by
pydantic against the parameter's annotation, as far as Python can check types at runtime:

- an annotation that can't be checked (a string that can't be evaluated, a TypeVar, a Protocol
  that isn't `@runtime_checkable`) accepts anything there;
- classes are checked with isinstance, `Callable` by being callable, containers by their contents.

A callable whose parameters can't be inspected (some built-ins) is called with the arguments as
given, unchecked.
"""

import collections.abc
import inspect
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, ForwardRef, Literal, TypeVar, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from otter_dev.errors import InvalidInput

__all__ = ["Bound", "Signature", "describe", "signature_of"]

_CONFIG = ConfigDict(arbitrary_types_allowed=True, hide_input_in_errors=True)


@dataclass
class Bound:
    """Arguments matched to parameters: `named` by parameter name (and extra keywords, for a
    `**kwargs`), `star` the extra positional ones (for a `*args`)."""

    named: dict[str, object] = field(default_factory=dict)
    star: list[object] = field(default_factory=list)


@dataclass(frozen=True)
class Signature:
    """The parameters of a callable; None-like (`inspectable` False) when they can't be read."""

    title: str
    parameters: tuple[inspect.Parameter, ...]
    inspectable: bool = True

    @property
    def _by_name(self) -> dict[str, inspect.Parameter]:
        return {parameter.name: parameter for parameter in self.parameters}

    def _var(self, kind: inspect._ParameterKind) -> inspect.Parameter | None:
        return next((parameter for parameter in self.parameters if parameter.kind is kind), None)

    def bind(self, arguments: Mapping[str, object] | list[object], *, where: str) -> Bound:
        """Match `arguments` to the parameters: unknown names and missing required parameters are
        errors. Nothing is validated yet."""
        if not self.inspectable:
            if isinstance(arguments, list):
                return Bound(star=list(arguments))
            return Bound(named=dict(arguments))
        by_name = self._by_name
        var_keyword = self._var(inspect.Parameter.VAR_KEYWORD)
        var_positional = self._var(inspect.Parameter.VAR_POSITIONAL)
        bound = Bound()
        if isinstance(arguments, list):
            positional = [
                parameter
                for parameter in self.parameters
                if parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD)
            ]
            for index, value in enumerate(arguments):
                if index < len(positional):
                    bound.named[positional[index].name] = value
                elif var_positional is not None:
                    bound.star.append(value)
                else:
                    raise InvalidInput(f"{where}: {self.title} takes at most {len(positional)} arguments in order, got {len(arguments)}")
        else:
            unknown = []
            for name, value in arguments.items():
                parameter = by_name.get(name)
                if parameter is not None and parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
                    bound.named[name] = value
                elif var_keyword is not None:
                    bound.named[name] = value
                else:
                    unknown.append(name)
            if unknown:
                raise InvalidInput(f"{where}: {self.title} has no parameter {', '.join(map(repr, unknown))}; {self._listing()}")
            given_positional_only = [
                parameter.name for parameter in self.parameters if parameter.kind is parameter.POSITIONAL_ONLY
            ]
            for position, name in enumerate(given_positional_only):
                if name not in bound.named and any(later in bound.named for later in given_positional_only[position + 1 :]):
                    raise InvalidInput(f"{where}: {self.title}: {name!r} must be given, since a later positional-only parameter is")
        missing = [
            parameter.name
            for parameter in self.parameters
            if parameter.default is parameter.empty
            and parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
            and parameter.name not in bound.named
        ]
        if missing:
            raise InvalidInput(f"{where}: {self.title} needs {', '.join(map(repr, missing))}; {self._listing()}")
        return bound

    def validate(self, values: Mapping[str, object], *, where: str) -> dict[str, object]:
        """`values` (some of the bound arguments, by name) validated against their annotations."""
        if not self.inspectable:
            return dict(values)
        by_name = self._by_name
        var_keyword = self._var(inspect.Parameter.VAR_KEYWORD)
        validated: dict[str, object] = {}
        for name, value in values.items():
            parameter = by_name.get(name)
            if parameter is None or parameter.kind is parameter.VAR_KEYWORD:
                parameter = var_keyword
            annotation = Any if parameter is None else parameter.annotation
            validated[name] = _validate(annotation, value, f"{where}: {name}")
        return validated

    def validate_star(self, values: list[object], *, where: str) -> list[object]:
        var_positional = self._var(inspect.Parameter.VAR_POSITIONAL)
        if not self.inspectable or var_positional is None:
            return list(values)
        return [_validate(var_positional.annotation, value, f"{where}: {var_positional.name}[{index}]") for index, value in enumerate(values)]

    def call(self, function: Callable[..., object], named: Mapping[str, object], star: list[object]) -> object:
        """Call `function`: positional-only parameters (and every positional one, when there are
        extra positional arguments) in order, the rest by name."""
        keywords = dict(named)
        positional: list[object] = []
        if self.inspectable:
            for parameter in self.parameters:
                takes_position = parameter.kind is parameter.POSITIONAL_ONLY or (
                    star and parameter.kind is parameter.POSITIONAL_OR_KEYWORD
                )
                if takes_position and parameter.name in keywords:
                    positional.append(keywords.pop(parameter.name))
        return function(*positional, *star, **keywords)

    def _listing(self) -> str:
        names = [
            ("*" if p.kind is p.VAR_POSITIONAL else "**" if p.kind is p.VAR_KEYWORD else "") + p.name
            for p in self.parameters
        ]
        return f"parameters: {', '.join(names)}" if names else "it takes no parameters"


def signature_of(function: Callable[..., object], title: str) -> Signature:
    """The parameters of `function`, with annotations made checkable (see the module docstring)."""
    try:
        signature = inspect.signature(function, eval_str=True)
    except (NameError, TypeError, SyntaxError, AttributeError):
        try:
            signature = inspect.signature(function)
        except (TypeError, ValueError):
            return Signature(title=title, parameters=(), inspectable=False)
    except ValueError:
        return Signature(title=title, parameters=(), inspectable=False)
    parameters = tuple(
        parameter.replace(annotation=Any if parameter.annotation is parameter.empty else _checkable(parameter.annotation))
        for parameter in signature.parameters.values()
    )
    return Signature(title=title, parameters=parameters)


def _is_unchecked_protocol(kind: object) -> bool:
    return (
        isinstance(kind, type)
        and getattr(kind, "_is_protocol", False) is True
        and getattr(kind, "_is_runtime_protocol", False) is not True
    )


def _checkable(annotation: object) -> object:
    """`annotation` with every part that can't be checked at runtime replaced by Any."""
    if isinstance(annotation, str | ForwardRef | TypeVar) or _is_unchecked_protocol(annotation):
        return Any
    origin = get_origin(annotation)
    if origin is None:
        return annotation
    if _is_unchecked_protocol(origin):
        return Any
    arguments = get_args(annotation)
    if origin is Annotated:
        base = _checkable(arguments[0])
        return annotation if base is arguments[0] else Annotated[(base, *annotation.__metadata__)]  # type: ignore[attr-defined]
    if origin is Literal or origin is collections.abc.Callable:
        return annotation
    relaxed = tuple(argument if argument is Ellipsis else _checkable(argument) for argument in arguments)
    if relaxed == arguments:
        return annotation
    if origin is Union or origin is types.UnionType:
        return Union[relaxed]  # noqa: UP007 - built from a tuple of types
    try:
        return annotation.copy_with(relaxed)  # type: ignore[attr-defined]
    except AttributeError:
        try:
            return origin[relaxed]
        except TypeError:
            return Any


_MODELS: dict[object, type[BaseModel]] = {}


def _model(annotation: object) -> type[BaseModel]:
    """A one-field pydantic model for `annotation`, cached. An annotation pydantic can't build a
    schema for accepts anything."""
    key = annotation if _hashable(annotation) else id(annotation)
    found = _MODELS.get(key)
    if found is None:
        try:
            found = create_model("Argument", __config__=_CONFIG, value=(annotation, ...))  # type: ignore[arg-type]  # any annotation
        except Exception:  # noqa: BLE001 - pydantic has several schema-generation errors
            found = create_model("Argument", __config__=_CONFIG, value=(Any, ...))
        _MODELS[key] = found
    return found


def _hashable(value: object) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


def _validate(annotation: object, value: object, where: str) -> object:
    try:
        return _model(annotation).model_validate({"value": value}).value  # type: ignore[attr-defined]
    except ValidationError as exc:
        raise InvalidInput(f"{where}: {describe(exc, drop_first=True)}") from exc


def describe(exc: ValidationError, *, drop_first: bool = False) -> str:
    """A validation error as text, without the values given (they could be secrets)."""
    lines = []
    for error in exc.errors(include_input=False, include_url=False, include_context=False):
        location = error["loc"][1:] if drop_first else error["loc"]
        at = ".".join(str(part) for part in location)
        lines.append(f"{at}: {error['msg']}" if at else str(error["msg"]))
    return "; ".join(lines)

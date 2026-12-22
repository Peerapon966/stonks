"""Lightweight Starlette routing, error handling, and stdlib request validation."""

from dataclasses import dataclass
import math
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union

from starlette.background import BackgroundTasks
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute

_UNSET = object()
_TRUE = frozenset(("1", "true", "yes", "on", "t", "y"))
_FALSE = frozenset(("0", "false", "no", "off", "f", "n"))


class HTTPException(StarletteHTTPException):
    def __init__(self, status_code: int, detail: Any = None, headers: Optional[Dict[str, str]] = None) -> None:
        super().__init__(status_code=status_code, detail="" if isinstance(detail, dict) else detail, headers=headers)
        if detail is not None:
            self.detail = detail


async def http_exception_handler(_req: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


class Router:
    def __init__(self, prefix: str = "", auth_dep: Optional[Callable[[Request], Awaitable[Any]]] = None) -> None:
        self.prefix, self.default_auth = prefix.rstrip("/"), auth_dep
        self.routes: List[Union[Route, WebSocketRoute]] = []

    def _add(self, method: str, path: str, auth_dep: Any = _UNSET):
        guard = self.default_auth if auth_dep is _UNSET else auth_dep
        full_path = f"{self.prefix}{path}" if path else (self.prefix or "/")

        def decorator(fn: Callable[..., Awaitable[Any]]):
            async def endpoint(request: Request) -> Response:
                if guard is not None:
                    await guard(request)
                res = await fn(request)
                return res if isinstance(res, Response) else JSONResponse(res)

            self.routes.append(Route(full_path, endpoint, methods=[method], name=fn.__name__))
            return fn

        return decorator

    def get(self, path: str, *, auth_dep: Any = _UNSET): return self._add("GET", path, auth_dep=auth_dep)
    def post(self, path: str, *, auth_dep: Any = _UNSET): return self._add("POST", path, auth_dep=auth_dep)
    def put(self, path: str, *, auth_dep: Any = _UNSET): return self._add("PUT", path, auth_dep=auth_dep)
    def delete(self, path: str, *, auth_dep: Any = _UNSET): return self._add("DELETE", path, auth_dep=auth_dep)

    def websocket(self, path: str):
        full_path = f"{self.prefix}{path}" if path else (self.prefix or "/")
        def decorator(fn: Callable[..., Awaitable[Any]]):
            self.routes.append(WebSocketRoute(full_path, fn, name=fn.__name__))
            return fn
        return decorator


def _err422(msg: str) -> HTTPException:
    return HTTPException(status_code=422, detail=msg)


def _check_bounds(name: str, num: float, ge: Optional[float], gt: Optional[float], le: Optional[float]) -> None:
    if ge is not None and num < ge: raise _err422(f"{name}: must be >= {ge}.")
    if gt is not None and num <= gt: raise _err422(f"{name}: must be > {gt}.")
    if le is not None and num > le: raise _err422(f"{name}: must be <= {le}.")


async def read_json_object(request: Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception as exc:
        raise _err422("Request body must be valid JSON.") from exc
    if not isinstance(data, dict):
        raise _err422("Request body must be a JSON object.")
    return data


def path_int(request: Request, name: str) -> int:
    try:
        return int(request.path_params.get(name))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise _err422(f"Invalid integer path parameter '{name}'.") from exc


def q_bool(request: Request, name: str, default: bool = False) -> bool:
    raw = request.query_params.get(name)
    if not raw: return default
    low = raw.strip().lower()
    if low in _TRUE: return True
    if low in _FALSE: return False
    raise _err422(f"Query parameter '{name}' must be a boolean.")


def q_int(request: Request, name: str, default: int, *, ge: Optional[int] = None, le: Optional[int] = None) -> int:
    raw = request.query_params.get(name)
    if not raw: return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise _err422(f"Query parameter '{name}' must be an integer.") from exc
    _check_bounds(f"Query parameter '{name}'", val, ge, None, le)
    return val


def q_str(request: Request, name: str, default: Optional[str] = "", *, required: bool = False, min_len: Optional[int] = None, max_len: Optional[int] = None) -> str:
    raw = request.query_params.get(name)
    if raw is None:
        if required: raise _err422(f"Missing required query parameter '{name}'.")
        return default or ""
    if min_len is not None and len(raw) < min_len: raise _err422(f"Query parameter '{name}' too short.")
    if max_len is not None and len(raw) > max_len: raise _err422(f"Query parameter '{name}' too long.")
    return raw


@dataclass(frozen=True)
class Field:
    kind: str
    required: bool = False
    default: Any = _UNSET
    nullable: bool = False
    min_len: Optional[int] = None
    max_len: Optional[int] = None
    ge: Optional[float] = None
    gt: Optional[float] = None
    le: Optional[float] = None
    pattern: Optional[str] = None
    item_kind: Optional[str] = None
    item_schema: Optional[Dict[str, "Field"]] = None
    dict_val_schema: Optional[Dict[str, "Field"]] = None


def _coerce(name: str, val: Any, s: Field) -> Any:
    if val is None:
        if s.nullable: return None
        raise _err422(f"{name}: cannot be null.")
    k = s.kind
    if k == "str":
        if not isinstance(val, str): raise _err422(f"{name}: must be a string.")
        if s.min_len is not None and len(val) < s.min_len: raise _err422(f"{name}: min length {s.min_len}.")
        if s.max_len is not None and len(val) > s.max_len: raise _err422(f"{name}: max length {s.max_len}.")
        if s.pattern is not None and not re.search(s.pattern, val): raise _err422(f"{name}: invalid format.")
        return val
    if k == "bool":
        if isinstance(val, bool): return val
        if isinstance(val, str) and (low := val.strip().lower()) in _TRUE | _FALSE: return low in _TRUE
        raise _err422(f"{name}: must be a boolean.")
    if k in ("int", "float"):
        if isinstance(val, bool): raise _err422(f"{name}: must be a number.")
        try:
            fnum = float(val)
        except (TypeError, ValueError) as exc:
            raise _err422(f"{name}: must be a number.") from exc
        if not math.isfinite(fnum) or (k == "int" and not fnum.is_integer()):
            raise _err422(f"{name}: must be a finite {k}.")
        num: Any = int(fnum) if k == "int" else fnum
        _check_bounds(name, num, s.ge, s.gt, s.le)
        return num
    if k == "list":
        if not isinstance(val, list): raise _err422(f"{name}: must be a list.")
        if s.min_len is not None and len(val) < s.min_len: raise _err422(f"{name}: min items {s.min_len}.")
        if s.max_len is not None and len(val) > s.max_len: raise _err422(f"{name}: max items {s.max_len}.")
        if s.item_schema is not None:
            return [validate_body(x, s.item_schema) if isinstance(x, dict) else (_ for _ in ()).throw(_err422(f"{name}[{i}]: must be an object.")) for i, x in enumerate(val)]
        return [_coerce(f"{name}[{i}]", x, Field(s.item_kind)) for i, x in enumerate(val)] if s.item_kind else val
    if k == "dict":
        if not isinstance(val, dict): raise _err422(f"{name}: must be an object.")
        if s.dict_val_schema is not None:
            return {str(dk): (None if dv is None else (validate_body(dv, s.dict_val_schema, exclude_unset=True) if isinstance(dv, dict) else (_ for _ in ()).throw(_err422(f"{name}.{dk}: must be an object.")))) for dk, dv in val.items()}
        return val
    return val


def validate_body(raw: Dict[str, Any], schema: Dict[str, Field], *, exclude_unset: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for name, s in schema.items():
        if name not in raw:
            if s.required: raise _err422(f"{name}: required.")
            if not exclude_unset:
                out[name] = [] if s.default == [] else ({} if s.default == {} else (None if s.default is _UNSET else s.default))
        else:
            out[name] = _coerce(name, raw[name], s)
    return out


async def parse_validated(request: Request, schema: Dict[str, Field], *, exclude_unset: bool = False) -> Dict[str, Any]:
    return validate_body(await read_json_object(request), schema, exclude_unset=exclude_unset)

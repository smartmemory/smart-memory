"""Which file, function and class names an automatic report may carry.

A file counts when Python, SmartMemory or a package on PACKAGES put it there. A function
or class name counts when it is written in such a file. Being importable, or being in
site-packages, is not enough: the user's own packages are installed the same way.
"""

import importlib.metadata
import importlib.util
import logging
import os
import re
import sys
import sysconfig
from functools import lru_cache
from importlib.machinery import FrozenImporter, SourceFileLoader, SourcelessFileLoader
from pathlib import Path
from types import CodeType

log = logging.getLogger(__name__)

# ── 1. Fixed lists ───────────────────────────────────────────────────────────

OTHER = "<other>"
OUR_PACKAGES = ("smartmemory_app", "smartmemory")
# Import name -> the distribution(s) that install it, for everything ``smartmemory[lite]``
# brings in. Any other installed package is the user's business and has no name here.
PACKAGES = {
    # The import name is the distribution name, or that name with "_" for "-".
    **{
        name: name.replace("_", "-")
        for name in (
            "aiofile annotated_doc annotated_types anyio attrs beartype blis cachetools "
            "caio catalogue certifi cffi charset_normalizer click cloudpathlib colorama "
            "confection cryptography cyclopts cymem distro docstring_parser "
            "email_validator exceptiongroup fastapi filelock flatbuffers fsspec h11 "
            "hf_xet httpcore httpcore2 httpx httpx2 huggingface_hub idna "
            "importlib_metadata jeepney jinja2 jiter joserfc jsonref jsonschema "
            "jsonschema_path jsonschema_specifications keyring mako markupsafe mcp "
            "mcp_types mdit_py_plugins mdurl more_itertools murmurhash networkx numkong "
            "numpy onnxruntime openai openapi_pydantic packaging pathable platformdirs "
            "preshed psutil pycparser pydantic pydantic_core pydantic_settings pygments "
            "pyperclip referencing regex requests rfc8785 rich rich_rst secretstorage "
            "setuptools shellingham smart_open smartmemory_client smartmemory_mcp "
            "sniffio socksio spacy spacy_legacy spacy_loggers srsly sse_starlette "
            "starlette tenacity textual thinc tiktoken tokenizers tomli_w tqdm "
            "tree_sitter tree_sitter_javascript tree_sitter_typescript truststore typer "
            "typing_extensions typing_inspection tzdata uncalled_for urllib3 usearch "
            "uvicorn wasabi watchfiles weasel websockets wrapt zipp"
        ).split()
    },
    "attr": "attrs",
    "backports": "backports-tarfile",
    "dateutil": "python-dateutil",
    "dns": "dnspython",
    "dotenv": "python-dotenv",
    "fastmcp": "fastmcp fastmcp-slim",
    "google": "protobuf",
    "griffe": "griffelib",
    "jaraco": "jaraco-classes jaraco-context jaraco-functools",
    "jwt": "pyjwt",
    "key_value": "py-key-value-aio",
    "linkify_it": "linkify-it-py",
    "markdown_it": "markdown-it-py",
    "multipart": "python-multipart",
    "opentelemetry": "opentelemetry-api",
    "python_multipart": "python-multipart",
    "rpds": "rpds-py",
    "socks": "pysocks",
    "sockshandler": "pysocks",
    "tiktoken_ext": "tiktoken",
    "vaderSentiment": "vadersentiment",
    "wikipediaapi": "wikipedia-api",
    "win32ctypes": "pywin32-ctypes",
    "yaml": "pyyaml",
}
# Exception classes made in C: their names stand in no Python file.
C_CLASSES = {
    module: frozenset(names.split())
    for module, names in {
        "_csv": "Error",
        "_lzma": "LZMAError",
        "_queue": "Empty",
        "binascii": "Error Incomplete",
        "builtins": "ExceptionGroup",
        "onnxruntime.capi.onnxruntime_pybind11_state": "EPFail EngineError Fail "
        "InvalidArgument InvalidGraph InvalidProtobuf ModelLoaded NoModel NoSuchFile "
        "NotImplemented RuntimeException",
        "pydantic_core._pydantic_core": "PydanticSerializationError SchemaError "
        "ValidationError",
        "socket": "gaierror herror",
        "sqlite3": "DataError DatabaseError Error IntegrityError InterfaceError "
        "InternalError NotSupportedError OperationalError ProgrammingError Warning",
        "struct": "error",
        "xml.parsers.expat": "ExpatError",
        "zlib": "error",
    }.items()
}

# ── 2. Files ─────────────────────────────────────────────────────────────────
# A label is a path from the package on: ``smartmemory_app/cli.py``, ``click/core.py``.


@lru_cache(maxsize=1)
def our_roots() -> dict[str, Path]:
    """Package name -> its real directory, found without importing the package."""
    roots = {"smartmemory_app": Path(os.path.realpath(__file__)).parent}
    try:
        spec = importlib.util.find_spec("smartmemory")
    except (ImportError, ValueError):
        spec = None
    if spec and spec.origin:  # A plain folder of that name has no origin.
        roots["smartmemory"] = Path(os.path.realpath(spec.origin)).parent
    return roots


@lru_cache(maxsize=None)
def _recorded(distribution: str) -> dict[str, str]:
    """Label -> real path of each file pip wrote for this distribution."""
    try:
        found = importlib.metadata.distribution(distribution)
        return {
            file.as_posix(): os.path.realpath(found.locate_file(file))
            for file in found.files or ()
            if file.suffix == ".py"
        }
    except (importlib.metadata.PackageNotFoundError, OSError):
        return {}


@lru_cache(maxsize=4096)
def installed(label: str) -> str | None:
    """The one decision whether a file has a name. Its real path, or None."""
    if label.startswith("<frozen "):
        return label if _frozen(label) else None
    parts = label.split("/")
    if not label.endswith(".py") or not all(
        re.fullmatch(r"\w[\w.-]*", p) for p in parts
    ):
        return None
    top = parts[0].removesuffix(".py")
    if top in OUR_PACKAGES:
        root = our_roots().get(top)
        # The published core has compiled files only.
        paths = [root.joinpath(*parts[1:])] if root else []
        paths += [path.with_suffix(".pyc") for path in paths]
    elif top in PACKAGES:
        found = (_recorded(name).get(label) for name in PACKAGES[top].split())
        paths = [Path(path) for path in found if path]
    elif top in sys.stdlib_module_names:
        roots = {sysconfig.get_path(key) for key in ("stdlib", "platstdlib")}
        paths = [Path(root, label) for root in roots if root]
    else:
        return None
    return next((os.path.realpath(path) for path in paths if path.is_file()), None)


def _frozen(label: str) -> CodeType | None:
    """The code of a standard library module that is built into Python itself."""
    match = re.fullmatch(r"<frozen ([\w.]+)>", label)
    if match is None or match[1].split(".")[0] not in sys.stdlib_module_names:
        return None
    name = {
        "importlib._bootstrap": "_frozen_importlib",
        "importlib._bootstrap_external": "_frozen_importlib_external",
    }.get(match[1], match[1])
    try:
        return FrozenImporter.get_code(name)
    except ImportError:
        return None


@lru_cache(maxsize=4096)
def code_path(filename: str) -> str:
    """The label of a file that has one, ``<other>`` for any other file.

    The part before the package is never returned: a virtual environment sits in the
    user's project folder.
    """
    if filename.startswith("<"):
        return filename if installed(filename) else OTHER
    if not os.path.isabs(filename):
        # Compiled core files name the folder they were built in.
        label = filename.replace("\\", "/").removeprefix("build/lib/")
        ours = label.split("/", 1)[0] in OUR_PACKAGES
        return label if ours and (installed(label) or "").endswith(".pyc") else OTHER
    path = Path(os.path.realpath(filename))
    parts = path.with_suffix(".py").parts if path.suffix == ".pyc" else path.parts
    for start in range(1, len(parts)):
        label = "/".join(parts[start:])
        if installed(label) == str(path):
            return label
    return OTHER


def is_ours(path: str) -> bool:
    return path.split("/", 1)[0] in OUR_PACKAGES


# ── 3. Functions and classes ─────────────────────────────────────────────────


@lru_cache(maxsize=512)
def _names(label: str) -> tuple[frozenset[str], frozenset[str]]:
    """Function names, and all names, written in this file. It is read, never run.

    Code made at run time can claim any file and carry any name, so a name counts only
    when the file itself has it.
    """
    path = installed(label)
    if path is None:
        return frozenset(), frozenset()
    try:
        if label.startswith("<"):
            code = _frozen(label)
        else:
            loader = SourcelessFileLoader if path.endswith(".pyc") else SourceFileLoader
            code = loader("_", path).get_code("_")
    except Exception as exc:
        log.warning("Names in %s left out (%s)", label, type(exc).__name__)
        return frozenset(), frozenset()
    functions, words, rest = set(), set(), [code]
    while rest:
        item = rest.pop()
        if isinstance(item, CodeType):
            functions.add(item.co_name)
            words.update(item.co_names)
            rest.extend(item.co_consts)
        elif isinstance(item, (tuple, frozenset)):
            rest.extend(item)
        elif isinstance(item, str) and item.isidentifier():
            words.add(item)  # ``__all__`` of a package that renames its classes.
    return frozenset(functions), frozenset(functions | words)


def function_names(label: str) -> frozenset[str]:
    return _names(label)[0]


def _attributes(module) -> dict:
    """What a loaded module holds. sys.modules can hold any object, None included."""
    found = getattr(module, "__dict__", None)
    return found if isinstance(found, dict) else {}


def _has_name(cls: type) -> bool:
    """The class is where it says it is, and its name is written there."""
    name = cls.__name__
    if not isinstance(cls.__module__, str):
        return False
    module = sys.modules.get(cls.__module__)
    if _attributes(module).get(name) is not cls:
        return False
    if name in C_CLASSES.get(cls.__module__, ()):
        return True
    if cls.__module__ == "builtins":
        return not cls.__flags__ & 1 << 9  # Py_TPFLAGS_HEAPTYPE: made at run time.
    return name in _names(code_path(getattr(module, "__file__", None) or ""))[1]


def class_name(exc: BaseException) -> str:
    """The nearest class whose name is written in Python, SmartMemory or a listed package.

    A class made at run time, or one from the user's own code, is reported as its
    nearest known base, so its name cannot carry text.
    """
    return next(
        (c.__name__ for c in type(exc).__mro__ if _has_name(c)), "BaseException"
    )


def is_class_name(name: str) -> bool:
    """``class_name`` can return this text: a loaded exception class has it."""
    found = [_attributes(module).get(name) for module in list(sys.modules.values())]
    return any(
        isinstance(cls, type)
        and issubclass(cls, BaseException)
        and cls.__name__ == name
        and _has_name(cls)
        for cls in found
    )

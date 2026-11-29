"""Ustvari gRPC kodo iz proto/mbajk.proto ob prvem zagonu (ujema se z nameščeno različico grpcio)."""

import importlib
import subprocess
import sys
from pathlib import Path

MAPA = Path(__file__).resolve().parent


def poskrbi() -> None:
    if str(MAPA) not in sys.path:
        sys.path.insert(0, str(MAPA))
    try:
        importlib.import_module("mbajk_pb2_grpc")
        return
    except ImportError:
        pass
    subprocess.run([sys.executable, "-m", "grpc_tools.protoc", f"-I{MAPA / 'proto'}", f"--python_out={MAPA}",
                    f"--grpc_python_out={MAPA}", str(MAPA / "proto" / "mbajk.proto")], check=True)
    importlib.invalidate_caches()


poskrbi()
import mbajk_pb2 as pb  # noqa: E402
import mbajk_pb2_grpc as pb_grpc  # noqa: E402

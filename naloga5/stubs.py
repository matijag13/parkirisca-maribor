"""Poskrbi, da obstajata generirani datoteki parkirisca_pb2.py in parkirisca_pb2_grpc.py.

Generirani kodi se ujemata z nameščeno različico knjižnic grpcio/protobuf, zato ju ne hranimo v repozitoriju,
ampak ju ob prvem zagonu naredimo iz proto/parkirisca.proto.
"""

import importlib
import subprocess
import sys
from pathlib import Path

MAPA = Path(__file__).resolve().parent


def poskrbi() -> None:
    if str(MAPA) not in sys.path:
        sys.path.insert(0, str(MAPA))
    try:
        importlib.import_module("parkirisca_pb2_grpc")
        return
    except ImportError:
        pass
    ukaz = [sys.executable, "-m", "grpc_tools.protoc", f"-I{MAPA / 'proto'}", f"--python_out={MAPA}",
            f"--grpc_python_out={MAPA}", str(MAPA / "proto" / "parkirisca.proto")]
    subprocess.run(ukaz, check=True)
    importlib.invalidate_caches()


poskrbi()
import parkirisca_pb2 as pb  # noqa: E402
import parkirisca_pb2_grpc as pb_grpc  # noqa: E402

__all__ = ["pb", "pb_grpc"]

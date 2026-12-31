"""Roda uma etapa amarrada ao servidor: se passar do tempo, for cancelada ou o servidor cair, ela e os filhos morrem."""
import ctypes
import os
import subprocess
import threading
from ctypes import wintypes


class _Basico(ctypes.Structure):
    _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD), ("c", ctypes.c_size_t),
                ("d", ctypes.c_size_t), ("e", wintypes.DWORD), ("f", ctypes.c_size_t), ("g", wintypes.DWORD),
                ("h", wintypes.DWORD)]


class _Estendido(ctypes.Structure):
    _fields_ = [("basico", _Basico), ("io", ctypes.c_uint64 * 6), ("m", ctypes.c_size_t * 4)]


def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


class Processo:
    def __init__(self, args: list, limite_s: float, **kw):
        self.estourou = False
        self._k = _k32()
        self._trava = threading.Lock()
        self._job = self._k.CreateJobObjectW(None, None)
        info = _Estendido()
        info.basico.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not self._job or not self._k.SetInformationJobObject(self._job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.p = subprocess.Popen([str(a) for a in args], **kw)
        if not self._k.AssignProcessToJobObject(self._job, int(self.p._handle)):
            erro = ctypes.WinError(ctypes.get_last_error())
            self.p.kill()
            raise erro
        self._relogio = threading.Timer(limite_s, self._estourar)
        self._relogio.daemon = True
        self._relogio.start()

    def _estourar(self):
        self.estourou = True
        self.matar()

    def matar(self):
        with self._trava:
            if self._job:
                self._k.TerminateJobObject(self._job, 1)

    def fechar(self):
        """Encerra o que tiver sobrado da árvore e libera o controle."""
        self._relogio.cancel()
        self.matar()
        with self._trava:
            self._k.CloseHandle(self._job)
            self._job = None


SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

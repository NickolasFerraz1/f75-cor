"""Aplica uma cor fixa no AULA F75 (cabo, 258A:010C) conforme o sistema.

Usa o protocolo de https://github.com/bakiakyol/aula-f75-hub (MIT), commit f398da6,
clonado na pasta "aula-f75-hub" ao lado deste arquivo.

  python cor_teclado.py --ler     so le o teclado e salva o backup (nao grava nada)
  python cor_teclado.py           grava a cor do sistema atual
  python cor_teclado.py 00ffff    grava outra cor
  python cor_teclado.py ffffff f3=00ff00 lctrl=000000    cor diferente em algumas teclas
"""

import sys
import time
from pathlib import Path

# ---------------- configuracao ----------------
CORES = {"win32": "ff0000", "linux": "ffffff"}
# teclas com cor propria (000000 = apagada), ex.: {"f3": "00ff00", "lctrl": "000000"}
TECLAS = {"win32": {}, "linux": {"esc": "ff0000", "enter": "ff0000", "f3": "ff0000", "lctrl": "ff0000"}}
BRILHO = 7  # 0 a 9
# ----------------------------------------------

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI / "aula-f75-hub"))

from aula import backends  # noqa: E402
from aula import keymap as K  # noqa: E402
from aula import protocol as P  # noqa: E402
from aula.backends.base import PRODUCT_WIRED, VENDOR_WIRED, FeatureChannel, KeyGuard  # noqa: E402
from aula.errors import AulaError  # noqa: E402


def preparar_windows() -> None:
    """O projeto ainda nao tem acesso por cabo no Windows: usa o pacote hidapi."""
    import ctypes

    import hid

    def abrir(caminho: str):
        dev = hid.device()
        dev.open_path(caminho.encode("latin-1"))
        return dev

    class Canal(FeatureChannel):
        def __init__(self, caminho: str):
            self.dev = abrir(caminho)

        def set_feature(self, report: bytes) -> None:
            if self.dev.send_feature_report(report) < 0:
                raise AulaError(f"falha ao enviar: {self.dev.error()}")

        def get_feature(self, report_id: int, length: int) -> bytes:
            return bytes(self.dev.get_feature_report(report_id, length))

        def close(self) -> None:
            self.dev.close()

    class EsperaTeclas(KeyGuard):
        def wait_released(self, quiet: float = 0.4, limit: float = 5.0) -> None:
            estado = ctypes.windll.user32.GetAsyncKeyState
            inicio = ultima = time.monotonic()
            while time.monotonic() - ultima < quiet:
                if any(estado(vk) & 0x8000 for vk in range(0x08, 0xFF)):
                    ultima = time.monotonic()
                if time.monotonic() - inicio > limit:
                    raise AulaError("solte todas as teclas e tente de novo")
                time.sleep(0.02)

    def procurar() -> list[dict]:
        # so a colecao que tem o feature report 0x06 responde a esta leitura
        for info in hid.enumerate(VENDOR_WIRED, PRODUCT_WIRED):
            caminho = info["path"].decode("latin-1")
            try:
                dev = abrir(caminho)
            except OSError:
                continue
            try:
                resposta = dev.get_feature_report(P.WIRED_REPORT_ID, P.WIRED_REPORT_LEN)
            except (OSError, ValueError):
                continue
            finally:
                dev.close()
            if len(resposta) > P.WIRED_HEADER and resposta[0] == P.WIRED_REPORT_ID:
                return [{"path": caminho, "mode": "wired", "supported": True, "name": "AULA F75"}]
        return []

    backends.find_devices = procurar
    backends.open_device = lambda caminho, modo: (Canal(caminho), EsperaTeclas())


if sys.platform == "win32":
    preparar_windows()

from aula.device import Keyboard, find_devices  # noqa: E402


def salvar_backup(kb: Keyboard) -> None:
    """Guarda o estado original uma unica vez."""
    pasta = Path.home() / ".f75-backup"
    pasta.mkdir(exist_ok=True)
    for nome, ler in (("cmd_44.hex", lambda: kb.get_led().to_bytes()),
                      ("cmd_42.hex", kb.get_custom),
                      ("cmd_49.hex", kb.get_palette)):
        arquivo = pasta / nome
        if not arquivo.exists():
            arquivo.write_text(ler().hex())
            print("backup salvo:", arquivo)


def montar_cores(rgb: tuple[int, int, int], teclas: dict[str, str]) -> dict[int, tuple[int, int, int]]:
    """{indice: (r, g, b)} de todas as teclas, com as excecoes por nome."""
    nomes = {nome: indice for indice, nome, *_ in K.KEYS}
    desconhecidas = sorted(set(teclas) - set(nomes))
    if desconhecidas:
        raise ValueError(f"tecla desconhecida: {', '.join(desconhecidas)}")
    cores = {indice: rgb for indice in nomes.values()}
    cores.update({nomes[nome]: P.parse_rgb(cor) for nome, cor in teclas.items()})
    return cores


def aplicar(kb: Keyboard, cores: dict[int, tuple[int, int, int]]) -> None:
    led = kb.get_led()
    antes = led.to_bytes()
    custom = P.EFFECT_BY_NAME["custom"].hw
    led.effect = custom
    ajuste = led.slot(custom)
    ajuste.brightness = BRILHO
    led.set_slot(custom, ajuste)
    if led.to_bytes() != antes:
        kb.set_led(led)
    kb.set_custom(P.custom_from_colors(cores))


def main(args: list[str]) -> int:
    so_ler = "--ler" in args
    valores = [a for a in args if not a.startswith("--")]
    base = [a for a in valores if "=" not in a]
    excecoes = dict(a.lower().split("=", 1) for a in valores if "=" in a)
    try:
        rgb = P.parse_rgb(base[0] if base else CORES[sys.platform])
        # sem argumentos, valem as excecoes configuradas para o sistema
        cores = montar_cores(rgb, excecoes if valores else TECLAS[sys.platform])
        # no login o USB pode demorar alguns segundos
        for _ in range(10):
            if any(d["mode"] == "wired" for d in find_devices()):
                break
            time.sleep(2)
        else:
            print("Teclado nao encontrado no cabo; nada foi alterado.")
            return 1
        with Keyboard() as kb:
            if kb.mode != "wired":
                print("Teclado fora do cabo; nada foi alterado.")
                return 1
            salvar_backup(kb)
            if so_ler:
                led = kb.get_led()
                print(f"Leitura OK. Efeito atual: {led.effect}")
            else:
                aplicar(kb, cores)
                print("Cor aplicada:", P.rgb_hex(rgb))
    except (AulaError, OSError, KeyError, ValueError) as erro:
        print("Erro:", erro)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

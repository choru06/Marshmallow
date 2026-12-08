# SPDX-License-Identifier: MIT
"""Typed, opt-in per-app Wine environment settings. No runtime installation."""
from dataclasses import dataclass, replace

from .core import CompatError

GRAPHICS = ("default", "builtin", "native-first")
DEBUG = ("default", "quiet", "dll-load")
HUD = ("default", "fps", "device-fps")


@dataclass(frozen=True)
class WineRecipe:
    graphics: str = "default"
    debug: str = "default"
    hud: str = "default"
    dxvk_fps: int = 0

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != {"graphics", "debug", "hud", "dxvk_fps"}:
            raise CompatError("Wine 레시피 형식을 확인해 주세요.")
        if (value["graphics"] not in GRAPHICS or value["debug"] not in DEBUG
                or value["hud"] not in HUD or type(value["dxvk_fps"]) is not int
                or not (value["dxvk_fps"] == 0 or 15 <= value["dxvk_fps"] <= 240)):
            raise CompatError("지원하는 Wine 레시피 옵션을 선택해 주세요.")
        return cls(**value)

    def public(self):
        return {"graphics": self.graphics, "debug": self.debug,
                "hud": self.hud, "dxvk_fps": self.dxvk_fps}

    def environment(self):
        # Validate even direct constructor use. No arbitrary environment
        # keys, commands, DLL names, paths, or config strings are accepted.
        self.parse(self.public())
        env = {}
        if self.graphics != "default":
            mode = "b" if self.graphics == "builtin" else "n,b"
            env["WINEDLLOVERRIDES"] = "d3d9,d3d10core,d3d11,dxgi=" + mode
        if self.debug != "default":
            env["WINEDEBUG"] = "-all" if self.debug == "quiet" else "+loaddll"
        if self.hud != "default":
            env["DXVK_HUD"] = "fps" if self.hud == "fps" else "devinfo,fps"
        if self.dxvk_fps:
            # DXVK_FRAME_RATE was removed upstream. Current DXVK accepts
            # dxvk.maxFrameRate through DXVK_CONFIG. Older versions may ignore
            # it; do not claim a working limiter without runtime evidence.
            env["DXVK_CONFIG"] = "dxvk.maxFrameRate = " + str(self.dxvk_fps)
        return env


def apply_recipe(plan, recipe):
    if plan.engine != "wine" or plan.operation != "launch":
        raise CompatError("Wine 앱 실행에만 호환성 레시피를 적용할 수 있습니다.")
    env = dict(plan.environment)
    env.update(recipe.environment())
    return replace(plan, environment=tuple(env.items()))

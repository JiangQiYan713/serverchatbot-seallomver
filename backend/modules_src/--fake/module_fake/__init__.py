"""--fake module: a stand-in for module_MCserver (service "minecraft") with fake servers,
players and plugin answers, for debugging the website without a game server."""
from .module import setup

__all__ = ["setup"]

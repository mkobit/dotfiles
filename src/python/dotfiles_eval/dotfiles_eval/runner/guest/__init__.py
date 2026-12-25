"""Disposable guests for eval trials."""

from dotfiles_eval.runner.guest.base import GUEST_WORKSPACE, GuestConfig, GuestEnvironment, GuestError
from dotfiles_eval.runner.guest.openshell import OpenShellConfig, OpenShellEnvironment
from dotfiles_eval.runner.guest.sbx import SbxConfig, SbxEnvironment

__all__ = [
    "GUEST_WORKSPACE",
    "GuestConfig",
    "GuestEnvironment",
    "GuestError",
    "OpenShellConfig",
    "OpenShellEnvironment",
    "SbxConfig",
    "SbxEnvironment",
]

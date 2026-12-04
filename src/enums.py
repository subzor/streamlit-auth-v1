"""
This module defines enumerations used throughout the project.
"""
from enum import Enum


class ExtendedEnum(Enum):
    """
    An extended enumeration class that provides additional utility methods.
    """

    @classmethod
    def list(cls):
        return list(map(lambda c: c.value, cls))

class UserRoleType(ExtendedEnum):
    """
    Enumeration for user role types.
    """
    ADMIN = 'admin'
    USER = 'user'


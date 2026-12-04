from dataclasses import dataclass

"""
This module defines data models used throughout the project.
"""
@dataclass
class UserDetails:
    """
    A data class to hold user details.

    Attributes:
        id (int): The unique identifier for the user.
        email (str): The email address of the user.
        name (str): The full name of the user.
        username (str): The username of the user.
        password (str): The password of the user.
        role (str): The role of the user (e.g., admin, user).
        must_change_password (bool): True if the user has to set a new password after login.
    """
    id: int
    email: str
    name: str
    username: str
    password: str
    role: str
    must_change_password: bool = False

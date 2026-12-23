from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import UserManager as BaseManager
from django.db import models


class UserManager(BaseManager):
    """Email is the login. Django still needs a username, so we copy it."""

    def create_user(self, email, password=None, **extra):
        email = email.lower()
        return super().create_user(username=email, email=email, password=password, **extra)

    def create_superuser(self, email, password=None, **extra):
        email = email.lower()
        return super().create_superuser(username=email, email=email, password=password, **extra)


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer"
        ORGANISER = "organiser"

    email = models.EmailField(unique=True)
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=12, choices=Role, default=Role.CUSTOMER)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]
    objects = UserManager()

    def __str__(self):
        return self.email

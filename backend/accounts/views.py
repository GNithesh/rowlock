from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from config.errors import DomainError

from .models import User


class LoginThrottle(ScopedRateThrottle):
    def allow_request(self, request, view):
        view.throttle_scope = "login"
        return super().allow_request(request, view)


class RegisterSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    email = serializers.EmailField()
    password = serializers.CharField(max_length=128, validators=[validate_password])
    role = serializers.ChoiceField(choices=User.Role.choices, default=User.Role.CUSTOMER)

    def validate_email(self, value):
        if User.objects.filter(email=value.lower()).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()


def user_json(user):
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "can_check_in": user.role == User.Role.ORGANISER or user.door_events.exists(),
    }


@ensure_csrf_cookie
@api_view(["GET"])
@permission_classes([AllowAny])
def me(request):
    return Response({"user": user_json(request.user) if request.user.is_authenticated else None})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def register(request):
    data = RegisterSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    user = User.objects.create_user(**data.validated_data)
    login(request, user)
    return Response({"user": user_json(user)}, status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def log_in(request):
    user = authenticate(
        request,
        username=str(request.data.get("email", "")).lower(),
        password=str(request.data.get("password", "")),
    )
    if user is None:
        raise DomainError("Email or password is wrong.", code="bad_login")
    login(request, user)
    return Response({"user": user_json(user)})


@api_view(["POST"])
@permission_classes([AllowAny])
def log_out(request):
    logout(request)
    return Response({"user": None})

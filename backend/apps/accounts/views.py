"""HTTP-ручки регистрации, сессий, профиля и согласий."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.idempotency import idempotent
from apps.common.rate_limit import client_ip, enforce_login_request_limit

from .serializers import (
    ConsentInputSerializer,
    LoginSerializer,
    ProfileUpdateSerializer,
    RefreshSerializer,
    RegisterSerializer,
    user_payload,
)
from .services import (
    accept_consent,
    latest_consent,
    login_account,
    refresh_session,
    register_account,
    request_account_deletion,
    request_audio_deletion,
    revoke_session,
    update_profile,
)


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = register_account(**serializer.validated_data)
        return Response({"user": user_payload(user)}, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        ip = client_ip(request)
        enforce_login_request_limit(ip)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(login_account(ip=ip, **serializer.validated_data))


class RefreshView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(refresh_session(**serializer.validated_data))


class LogoutView(APIView):
    def post(self, request):
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        revoke_session(
            user=request.user,
            session_id=request.auth.pk,
            **serializer.validated_data,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(
            {
                "user": user_payload(request.user),
                "consent_version": latest_consent(request.user),
            }
        )

    @idempotent
    def patch(self, request):
        serializer = ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = update_profile(request.user, **serializer.validated_data)
        return Response({"user": user_payload(user)})

    @idempotent
    def delete(self, request):
        deletion = request_account_deletion(request.user)
        return Response(
            {"deletion_id": str(deletion.pk), "state": "pending"},
            status=status.HTTP_202_ACCEPTED,
        )


class AudioDeleteView(APIView):
    @idempotent
    def delete(self, request):
        request_audio_deletion(request.user)
        return Response({"state": "pending"}, status=status.HTTP_202_ACCEPTED)


class ConsentView(APIView):
    @idempotent
    def post(self, request):
        serializer = ConsentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        consent = accept_consent(request.user, **serializer.validated_data)
        return Response(
            {"version": consent.version, "accepted_at": consent.accepted_at},
            status=status.HTTP_201_CREATED,
        )

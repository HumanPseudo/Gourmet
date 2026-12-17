from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import (
    AuthenticationForm,
    UserChangeForm,
    UserCreationForm,
)

from . import lockout
from .models import User


class CustomUserCreationForm(UserCreationForm[User]):
    class Meta:
        model = User
        fields = ("email",)


class CustomUserChangeForm(UserChangeForm[User]):
    class Meta:
        model = User
        fields = ("email",)


class EmailAuthenticationForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Email o contraseña incorrectos.",
    }
    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    def clean(self):
        email = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if email and password:
            if lockout.is_locked(email, self.request):
                raise forms.ValidationError(
                    "Demasiados intentos fallidos. Intenta de nuevo en 15 minutos.",
                    code="locked",
                )
            self.user_cache = authenticate(
                self.request,
                email=email,
                password=password,
            )
            if self.user_cache is None:
                lockout.register_failure(email, self.request)
                raise self.get_invalid_login_error()
            lockout.reset(email, self.request)
        return self.cleaned_data

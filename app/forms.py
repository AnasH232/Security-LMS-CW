from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField
from wtforms.validators import EqualTo, InputRequired, Length, ValidationError
from wtforms.widgets import EmailInput

from .passwords import PASSWORD_ERROR, valid_password


def check_password_length(form, field):
    if not valid_password(field.data):
        raise ValidationError(PASSWORD_ERROR)


class LoginForm(FlaskForm):
    email = StringField(
        "University email",
        widget=EmailInput(),
        validators=[InputRequired(), Length(max=254)],
    )
    password = PasswordField("Password", validators=[InputRequired(), Length(max=256)])


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField(
        "Current password", validators=[InputRequired(), Length(max=256)]
    )
    new_password = PasswordField(
        "New password", validators=[InputRequired(), check_password_length]
    )
    confirm_password = PasswordField(
        "Confirm new password", validators=[InputRequired(), EqualTo("new_password")]
    )


class ResetPasswordForm(FlaskForm):
    email = StringField(
        "University email",
        widget=EmailInput(),
        validators=[InputRequired(), Length(max=254)],
    )
    code = PasswordField("One-time code", validators=[InputRequired(), Length(max=128)])
    new_password = PasswordField(
        "New password", validators=[InputRequired(), check_password_length]
    )
    confirm_password = PasswordField(
        "Confirm new password", validators=[InputRequired(), EqualTo("new_password")]
    )

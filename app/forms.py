from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField, TextAreaField
from wtforms.validators import (
    DataRequired,
    EqualTo,
    InputRequired,
    Length,
    ValidationError,
)
from wtforms.widgets import EmailInput

from .passwords import PASSWORD_ERROR, valid_password


def strip_text(value):
    return value.strip() if value else ""


def normalize_code(value):
    return strip_text(value).upper()


class CourseForm(FlaskForm):
    code = StringField(
        "Course code",
        filters=[normalize_code],
        validators=[DataRequired(), Length(max=30)],
    )
    name = StringField(
        "Course name",
        filters=[strip_text],
        validators=[DataRequired(), Length(max=200)],
    )
    description = TextAreaField(
        "Description", filters=[strip_text], validators=[Length(max=4000)]
    )


class NewCourseForm(CourseForm):
    department_id = SelectField("Department", coerce=int, validators=[InputRequired()])


class CourseStaffForm(FlaskForm):
    user_id = SelectField("Instructor", coerce=int, validators=[InputRequired()])
    can_grade = BooleanField("Can grade")


class EnrolmentForm(FlaskForm):
    user_id = SelectField("Student", coerce=int, validators=[InputRequired()])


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

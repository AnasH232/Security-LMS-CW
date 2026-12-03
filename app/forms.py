from decimal import Decimal

from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileRequired
from wtforms import (
    BooleanField,
    DateTimeLocalField,
    DecimalField,
    PasswordField,
    SelectField,
    StringField,
    TextAreaField,
)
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


class PDFForm(FlaskForm):
    document = FileField(
        "PDF file",
        validators=[FileRequired()],
        render_kw={"accept": ".pdf,application/pdf"},
    )


class MaterialForm(PDFForm):
    title = StringField(
        "Title", filters=[strip_text], validators=[DataRequired(), Length(max=200)]
    )


def validate_marks(form, field):
    value = field.data
    if (
        value is None
        or not value.is_finite()
        or not Decimal("0.01") <= value <= Decimal("999999.99")
        or value != value.quantize(Decimal("0.01"))
    ):
        raise ValidationError("Enter a positive mark with up to two decimal places.")


class GradeForm(FlaskForm):
    grade_value = DecimalField("Marks", validators=[InputRequired()])
    feedback = TextAreaField(
        "Feedback", filters=[strip_text], validators=[Length(max=8000)]
    )


class AssignmentForm(FlaskForm):
    title = StringField(
        "Assignment title",
        filters=[strip_text],
        validators=[DataRequired(), Length(max=200)],
    )
    description = TextAreaField(
        "Instructions",
        filters=[strip_text],
        validators=[DataRequired(), Length(max=8000)],
    )
    due_at = DateTimeLocalField(
        "Due date and time (UTC)", format="%Y-%m-%dT%H:%M", validators=[InputRequired()]
    )
    max_grade = DecimalField(
        "Maximum marks", validators=[InputRequired(), validate_marks]
    )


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

"""
Local replacement for the UK-WHO endpoints of the RCPCH Digital Growth Charts
API, running the rcpchgrowth library inside Pyodide.

Each public function takes a JSON request body (as a string, shaped like the
API's request body) and returns a JSON response body (as a string, shaped like
the API's response body), so the Dart code can parse results with the same
model classes it uses for the HTTP API.

The logic mirrors routers/ukwho.py and routers/validate_observation_value.py
in https://github.com/rcpch/digital-growth-charts-server.
"""

import io
import json
from contextlib import redirect_stdout
from datetime import date, datetime

from rcpchgrowth import (
    MAXIMUM_BMI_ERROR_SDS,
    MAXIMUM_HEIGHT_WEIGHT_OFC_ERROR_SDS,
    MINIMUM_BMI_ERROR_SDS,
    MINIMUM_HEIGHT_WEIGHT_OFC_ERROR_SDS,
    Measurement,
    chronological_calendar_age,
    corrected_decimal_age,
    create_chart,
    generate_fictional_child_data,
    sds_for_measurement,
)
from rcpchgrowth.constants.reference_constants import UK_WHO

MEASUREMENT_METHODS = ("height", "weight", "ofc", "bmi")
SEXES = ("male", "female")


class ApiError(Exception):
    """An error the API would report as an HTTP 422 response."""

    def __init__(self, msg, error_type="value_error", input=None):
        super().__init__(msg)
        self.detail = [
            {"loc": ["body"], "msg": str(msg), "type": error_type, "input": input}
        ]


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _dumps(value):
    return json.dumps(value, default=_json_default)


def _parse_date(value, field):
    try:
        # The API discards anything after the first 'T' in a datetime string
        return datetime.strptime(str(value).split("T")[0], "%Y-%m-%d").date()
    except ValueError:
        raise ApiError(f"{field} must be a date in the format YYYY-MM-DD.", input=field)


def _choice(body, field, choices):
    value = body.get(field)
    if value not in choices:
        raise ApiError(f"{field} must be one of {', '.join(choices)}.", input=field)
    return value


def _float(value, field):
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be a number.", input=field)


def _int_or_default(body, field, default):
    value = body.get(field)
    return default if value is None else int(value)


def _validate_observation_value(
    measurement_method,
    observation_value,
    sex,
    birth_date,
    observation_date,
    gestation_weeks,
    gestation_days,
):
    decimal_age = corrected_decimal_age(
        birth_date=birth_date,
        observation_date=observation_date,
        gestation_weeks=gestation_weeks,
        gestation_days=gestation_days,
    )

    calculated_sds = sds_for_measurement(
        observation_value=observation_value,
        measurement_method=measurement_method,
        sex=sex,
        reference=UK_WHO,
        age=decimal_age,
    )

    calendar_age = chronological_calendar_age(
        birth_date=birth_date,
        observation_date=observation_date,
    )

    units = "cm" if measurement_method in ["height", "ofc"] else "kg"
    boy_girl = "boy" if sex == "male" else "girl"
    age_phrase = "at birth" if calendar_age == "Birth date" else f"of {calendar_age}"

    if measurement_method == "bmi":
        if calculated_sds < MINIMUM_BMI_ERROR_SDS:
            raise ValueError("Body mass index cannot be less than -15 SD.")
        if calculated_sds > MAXIMUM_BMI_ERROR_SDS:
            raise ValueError("Body mass index cannot be more than +15 SD.")
    else:
        if measurement_method == "ofc":
            measurement_method = "Head circumference"
        if calculated_sds < MINIMUM_HEIGHT_WEIGHT_OFC_ERROR_SDS:
            raise ValueError(
                f"A {measurement_method} of {observation_value} {units} in a {boy_girl} {age_phrase} is less than -8 SD. Please recheck the measurement and date of birth."
            )
        if calculated_sds > MAXIMUM_HEIGHT_WEIGHT_OFC_ERROR_SDS:
            raise ValueError(
                f"A {measurement_method} of {observation_value} {units} in a {boy_girl} {age_phrase} is more than +8 SD. Please recheck the measurement and date of birth."
            )


def calculation(request_json):
    """Equivalent of POST /uk-who/calculation"""
    body = json.loads(request_json)

    birth_date = _parse_date(body.get("birth_date"), "birth_date")
    observation_date = _parse_date(body.get("observation_date"), "observation_date")
    measurement_method = _choice(body, "measurement_method", MEASUREMENT_METHODS)
    sex = _choice(body, "sex", SEXES)
    observation_value = _float(body.get("observation_value"), "observation_value")
    gestation_weeks = _int_or_default(body, "gestation_weeks", 40)
    gestation_days = _int_or_default(body, "gestation_days", 0)

    if birth_date > observation_date:
        raise ApiError("Birth date cannot be after observation date.", input="birth_date")

    try:
        _validate_observation_value(
            measurement_method,
            observation_value,
            sex,
            birth_date,
            observation_date,
            gestation_weeks,
            gestation_days,
        )
    except ValueError as err:
        raise ApiError(err, "value_error", "observation_value")
    except LookupError as err:
        raise ApiError(err, "lookup_error", "observation_value")

    try:
        result = Measurement(
            reference=UK_WHO,
            birth_date=birth_date,
            gestation_days=gestation_days,
            gestation_weeks=gestation_weeks,
            measurement_method=measurement_method,
            observation_date=observation_date,
            observation_value=observation_value,
            sex=sex,
            bone_age=body.get("bone_age"),
            bone_age_centile=body.get("bone_age_centile"),
            bone_age_sds=body.get("bone_age_sds"),
            bone_age_text=body.get("bone_age_text"),
            bone_age_type=body.get("bone_age_type"),
            events_text=body.get("events_text"),
        ).measurement
    except Exception as err:
        raise ApiError(err, "value_error", "calculation_error")

    return _dumps(result)


# Chart coordinates are expensive to generate and never change for a given
# set of arguments, so keep them for the lifetime of the frame.
_chart_cache = {}


def chart_coordinates(request_json):
    """Equivalent of POST /uk-who/chart-coordinates"""
    body = json.loads(request_json)

    sex = _choice(body, "sex", SEXES)
    measurement_method = _choice(body, "measurement_method", MEASUREMENT_METHODS)
    centile_format = body.get("centile_format") or "cole-nine-centiles"
    is_sds = bool(body.get("is_sds", False))

    key = _dumps([sex, measurement_method, centile_format, is_sds])
    if key not in _chart_cache:
        try:
            chart_data = create_chart(
                UK_WHO,
                centile_format,
                measurement_method=measurement_method,
                sex=sex,
                is_sds=is_sds,
            )
        except Exception:
            raise ApiError(
                f"Error creating {sex} {measurement_method} UK-WHO chart, using {centile_format} centile format."
            )
        _chart_cache[key] = _dumps({"centile_data": chart_data})

    return _chart_cache[key]


def fictional_child_data(request_json):
    """Equivalent of POST /uk-who/fictional-child-data"""
    body = json.loads(request_json)

    def get(field, default):
        value = body.get(field)
        return default if value is None else value

    try:
        result = generate_fictional_child_data(
            measurement_method=_choice(body, "measurement_method", MEASUREMENT_METHODS),
            sex=_choice(body, "sex", SEXES),
            start_chronological_age=float(get("start_chronological_age", 0.0)),
            end_age=float(get("end_age", 20.0)),
            gestation_weeks=int(get("gestation_weeks", 40)),
            gestation_days=int(get("gestation_days", 0)),
            measurement_interval_type=get("measurement_interval_type", "months"),
            measurement_interval_number=int(get("measurement_interval_number", 20)),
            start_sds=float(get("start_sds", 0)),
            drift=bool(get("drift", False)),
            drift_range=float(get("drift_range", -0.05)),
            noise=bool(get("noise", False)),
            noise_range=float(get("noise_range", 0.005)),
            reference=UK_WHO,
        )
    except ApiError:
        raise
    except Exception:
        raise ApiError("Not possible to create UK-WHO fictional child data.")

    return _dumps(result)


_HANDLERS = {
    "calculation": calculation,
    "chart-coordinates": chart_coordinates,
    "fictional-child-data": fictional_child_data,
}


def handle(method, request_json):
    """
    Dispatch a request. Always returns a JSON string of the form
    {"ok": true, "body": <response body>} or
    {"ok": false, "status": <HTTP-like status>, "body": {"detail": [...]}}
    so that errors cross the postMessage boundary in the API's error format.
    """
    handler = _HANDLERS.get(method)
    if handler is None:
        return _dumps(
            {"ok": False, "status": 404, "body": {"detail": f"Unknown method {method}"}}
        )

    try:
        # rcpchgrowth prints diagnostics (e.g. while building charts) which
        # would otherwise flood the browser console.
        with redirect_stdout(io.StringIO()):
            body = handler(request_json)
        return '{"ok": true, "body": ' + body + "}"
    except ApiError as err:
        return _dumps({"ok": False, "status": 422, "body": {"detail": err.detail}})
    except Exception as err:
        return _dumps({"ok": False, "status": 500, "body": {"detail": str(err)}})

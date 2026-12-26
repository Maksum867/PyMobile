"""Leaf UI components.

Each class is a small declarative node: it validates its own inputs, exposes
its state through plain attributes and serialises itself. Interaction is
reported through callbacks and, when the widget is mounted on a screen, through
the application event bus.
"""

from collections.abc import Sequence

from ._helpers import _WINDOWS_DRIVE_PATH as _WINDOWS_DRIVE_PATH
from ._helpers import LINK_SCHEMES as LINK_SCHEMES
from ._helpers import _alias as _alias
from ._helpers import _as_checked as _as_checked
from ._helpers import _deprecated_on_change as _deprecated_on_change
from ._helpers import _looks_like_image_source as _looks_like_image_source
from ._helpers import _parse_options as _parse_options
from ._helpers import _validated_url as _validated_url
from .basic import (
    Avatar,
    Badge,
    Button,
    Chip,
    DataTable,
    Image,
    Label,
    Link,
    Spacer,
)
from .basic import ButtonVariant as ButtonVariant
from .indicators import ProgressBar, ProgressText
from .inputs import (
    Checkbox,
    RatingBar,
    SearchBar,
    Slider,
    Stepper,
    Switch,
    TextInput,
)
from .selection import Dropdown, RadioButton, RadioGroup, SegmentedButtons

__all__ = [
    "Label",
    "Button",
    "TextInput",
    "Image",
    "Switch",
    "ProgressBar",
    "Spacer",
    "Slider",
    "Checkbox",
    "RatingBar",
    "Dropdown",
    "Chip",
    "Badge",
    "Stepper",
    "SearchBar",
    "RadioButton",
    "RadioGroup",
    "SegmentedButtons",
    "ProgressText",
    "Link",
    "DataTable",
    "Avatar",
]


def widget_names() -> Sequence[str]:
    """Names of the built-in components (used by docs and tests)."""
    return tuple(__all__)

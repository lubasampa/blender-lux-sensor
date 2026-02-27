from . import ui
from . import projector
from . import operators
from . import lux_sensor


def register():
    projector.register()
    operators.register()
    lux_sensor.register()
    ui.register()


def unregister():
    ui.unregister()
    lux_sensor.unregister()
    operators.unregister()
    projector.unregister()

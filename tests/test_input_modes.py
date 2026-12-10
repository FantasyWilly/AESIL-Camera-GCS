from ground_station import ControlMode, GroundStation


def test_control_mode_labels():
    assert ControlMode.XBOX.value == "xbox"
    assert ControlMode.KEYBOARD.value == "keyboard"


def test_ground_station_registers_and_selects_mode():
    station = GroundStation()
    station.register_mode(ControlMode.XBOX, lambda: "xbox")
    station.register_mode(ControlMode.KEYBOARD, lambda: "keyboard")

    assert station.select_mode(ControlMode.KEYBOARD) == "keyboard"
    assert station.current_mode == ControlMode.KEYBOARD

    assert station.select_mode(ControlMode.XBOX) == "xbox"
    assert station.current_mode == ControlMode.XBOX

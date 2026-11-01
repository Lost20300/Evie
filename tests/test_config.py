import pytest
from pydantic import ValidationError

from orion.config import Config, build_system_prompt, load_config


def test_shipped_config_is_valid():
    assert load_config().assistant.name == "Evie"


def test_persona_file_and_names_are_personalizable(tmp_path):
    persona = tmp_path / "persona.md"
    persona.write_text("Tu es {name}, l'ami de {user_name}.", encoding="utf-8")
    config = load_config()
    config.assistant.name = "Nova"
    config.assistant.user_name = "Sam"
    config.assistant.persona_file = str(persona)
    assert "Tu es Nova, l'ami de Sam." in build_system_prompt(config)


def test_a_separate_french_name_can_be_set():
    config = load_config()
    config.assistant.user_name = "Sam"
    config.assistant.user_name_fr = "Samuel"
    assert "When you reply in French, call them Samuel, never Sam." in build_system_prompt(config)


def test_the_french_name_is_optional():
    config = load_config()
    config.assistant.user_name_fr = None
    assert "When you reply in French" not in build_system_prompt(config)


def test_language_can_be_forced():
    config = load_config()
    config.assistant.language = "fr"
    assert "Always answer in French." in build_system_prompt(config)


def test_a_typo_in_the_config_is_reported():
    data = load_config().model_dump()
    data["assistant"]["nmae"] = "Oops"
    with pytest.raises(ValidationError):
        Config.model_validate(data)

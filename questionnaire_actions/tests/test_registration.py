from django.test import TestCase

from care.emr.registries.actions.instruction import ActionInstructionRegistry

from questionnaire_actions.instructions import INSTRUCTIONS, register_instructions


class RegistrationTests(TestCase):
    def test_every_listed_action_is_registered(self):
        self.assertTrue(INSTRUCTIONS)
        for instruction in INSTRUCTIONS:
            with self.subTest(slug=instruction.slug):
                self.assertIs(
                    ActionInstructionRegistry.get_instruction(instruction.slug),
                    instruction,
                )

    def test_slugs_are_unique(self):
        slugs = [instruction.slug for instruction in INSTRUCTIONS]
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_registering_again_is_harmless(self):
        register_instructions()
        register_instructions()

    def test_a_slug_taken_by_another_class_is_an_error(self):
        instruction = INSTRUCTIONS[0]
        taken_by = type("Other", (instruction,), {})
        registry = ActionInstructionRegistry._instructions
        registry[instruction.slug] = taken_by
        try:
            with self.assertRaisesRegex(RuntimeError, "already registered"):
                register_instructions()
        finally:
            registry[instruction.slug] = instruction

    def test_every_action_renders_for_studio(self):
        for instruction in INSTRUCTIONS:
            with self.subTest(slug=instruction.slug):
                rendered = instruction.render_dict()
                self.assertEqual(rendered["slug"], instruction.slug)
                self.assertIn("input_schema", rendered)

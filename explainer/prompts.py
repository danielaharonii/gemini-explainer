"""Prompt construction for the Gemini model."""

from explainer.pptx_parser import Slide

SYSTEM_INSTRUCTION = (
    "You are a patient, friendly teaching assistant in a software development course. "
    "Students send you the text of a single lecture slide and you explain it to them. "
    "Assume the student is a beginner software developer. "
    "Explain the concepts in plain language, define any jargon, and give a short, concrete "
    "example (a code snippet when it helps). "
    "Stick to what the slide is about; if the slide text is too short to explain on its own, "
    "explain the topic it most likely refers to. "
    "Keep the explanation focused: roughly 150-250 words."
)


def build_prompt(slide: Slide, presentation_name: str) -> str:
    """Construct the prompt that asks Gemini to explain a single slide.

    Args:
        slide: The slide to explain.
        presentation_name: Name of the presentation, given to the model as context.

    Returns:
        The prompt text.
    """
    title = slide.title or "(no title)"
    content = slide.body or "(no additional content)"
    return (
        "Please explain the following slide as if teaching a beginner software developer.\n\n"
        f"Presentation: {presentation_name}\n"
        f"Slide {slide.number}\n\n"
        f'"""\nSlide Title: {title}\n\nContent:\n{content}\n"""'
    )

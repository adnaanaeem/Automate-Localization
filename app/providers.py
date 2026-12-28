"""AI provider client setup, ported from localize_claude.py's
get_available_gemini_model() / setup_openai(), minus print()/env-var reads --
keys are passed in explicitly (they come from the OS keychain via config.py)."""


# Low-cost models, in order of preference. The "-latest" aliases keep working when version numbers retire.
GEMINI_MODELS = ('models/gemini-flash-lite-latest', 'models/gemini-3.5-flash-lite',
                 'models/gemini-2.5-flash-lite', 'models/gemini-flash-latest', 'models/gemini-2.5-flash')
OPENAI_MODELS = ('gpt-4o-mini', 'gpt-4.1-nano', 'gpt-4.1-mini')
PERMANENT = (400, 401, 403, 404)


class FallbackClient:
    """generate(prompt) -> text, moving to the next model when one fails."""

    def __init__(self, models, call):
        self.models = list(models)
        self._call = call

    def generate(self, prompt):
        errors = []
        for model in list(self.models):
            try:
                text = self._call(model, prompt)
            except Exception as e:
                errors.append(e)
                if _status(e) == 401:  # bad key: no other model will help
                    break
                continue
            # Start with the model that worked from now on.
            self.models.remove(model)
            self.models.insert(0, model)
            return text
        # Prefer a retryable error, so one missing model can't hide a rate limit.
        raise next((e for e in errors if _status(e) not in PERMANENT), errors[-1])


def get_gemini_client(api_key):
    """Returns (client, first model name). Raises on failure."""
    if not api_key:
        raise ValueError("Gemini API key is not set.")
    import google.generativeai as genai

    genai.configure(api_key=api_key)
    try:
        available = [
            m.name for m in genai.list_models()
            if 'generateContent' in m.supported_generation_methods
        ]
    except Exception as e:
        raise RuntimeError(f"Could not reach Gemini API: {e}") from e

    models = [m for m in GEMINI_MODELS if m in available]
    if not models:
        raise RuntimeError("No supported Gemini text model is available for this API key.")
    client = FallbackClient(
        models, lambda model, prompt: genai.GenerativeModel(model).generate_content(prompt).text)
    return client, models[0]


def get_openai_client(api_key):
    """Initializes the OpenAI client. Raises on failure."""
    if not api_key:
        raise ValueError("OpenAI API key is not set.")
    from openai import OpenAI
    openai = OpenAI(api_key=api_key)

    def call(model, prompt):
        return openai.chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}], temperature=0.2,
        ).choices[0].message.content

    return FallbackClient(OPENAI_MODELS, call), OPENAI_MODELS[0]


def _status(e):
    return getattr(e, "status_code", None) or getattr(e, "code", None)


def is_permanent_error(e):
    """True for errors a retry can't fix (bad request/key/model). Looks at the
    original SDK exception: Google uses .code, OpenAI uses .status_code."""
    cause = e.__cause__ or e
    return _status(cause) in PERMANENT


def get_client(provider, api_key):
    if provider == "gemini":
        client, model_name = get_gemini_client(api_key)
    elif provider == "openai":
        client, model_name = get_openai_client(api_key)
    else:
        raise ValueError(f"Unknown provider: {provider}")
    return client, model_name

"""A scripted stand-in for `parsextract.cli.ai_setup.Terminal` (shared by the wizard tests)."""

KEY = "sk-wizard-secret-0123456789"
URL = "https://api.example.com/v1"


class FakeTerminal:
    """Plays back answers in order. `KeyboardInterrupt` (the class) in the script simulates Ctrl+C."""

    def __init__(self, *answers, interactive=True):
        self.answers = list(answers)
        self.interactive = interactive
        self.secret_labels: list[str] = []
        self.plain_labels: list[str] = []

    def is_interactive(self):
        return self.interactive

    def _next(self):
        if not self.answers:
            raise EOFError
        answer = self.answers.pop(0)
        if answer is KeyboardInterrupt:
            raise KeyboardInterrupt
        return answer

    def ask(self, label):
        self.plain_labels.append(label)
        return self._next()

    def ask_secret(self, label):
        self.secret_labels.append(label)
        return self._next()


def answers(key=KEY, url=URL, model="vision-1", style="", name="", save="y", test="n"):
    return [key, url, model, style, name, save, test]

from html.parser import HTMLParser


class TextExtractor(HTMLParser):
    """Convert external markup to plain text and discard executable content."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignore = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.ignore += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.ignore:
            self.ignore -= 1

    def handle_data(self, data):
        if not self.ignore:
            self.parts.append(data)

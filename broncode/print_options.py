"""Kleine, zonder Windows te testen rekenregels voor afdrukken."""


def parse_page_range(value, page_count):
    if not value or page_count < 1:
        raise ValueError("Vul een geldig paginabereik in, bijvoorbeeld 1,3-5.")
    pages = []
    for part in value.split(","):
        part = part.strip()
        chunks = part.split("-")
        if len(chunks) == 1 and chunks[0].isdigit():
            indices = [int(chunks[0])]
        elif len(chunks) == 2 and all(x.isdigit() for x in chunks):
            start, end = map(int, chunks)
            if start > end:
                raise ValueError("Het eind van een paginabereik moet na het begin liggen.")
            indices = range(start, end + 1)
        else:
            raise ValueError("Vul pagina's in als 1,3-5.")
        for number in indices:
            if not 1 <= number <= page_count:
                raise ValueError(f"Pagina {number} bestaat niet (1-{page_count}).")
            if number - 1 not in pages:
                pages.append(number - 1)
    return pages


def print_dpi(quality):
    return {"concept": 120, "normaal": 180, "hoog": 300}[quality]


def fit_to_page(image_width, image_height, target_width, target_height):
    scale = min(target_width / image_width, target_height / image_height)
    return max(1, int(image_width * scale)), max(1, int(image_height * scale))

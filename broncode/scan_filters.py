"""Alternative recognition images; never replace pixels in the source PDF."""
from PIL import ImageOps,ImageFilter,ImageChops

def recognition_candidates(image):
    gray=image.convert('L');background=gray.filter(ImageFilter.GaussianBlur(max(8,min(gray.size)/45)))
    normalized=ImageOps.autocontrast(ImageChops.subtract(gray,background,offset=210))
    # A local threshold preserves faint strokes under uneven lighting better than
    # one global threshold. It is a candidate, selected only with coverage guards.
    local=gray.filter(ImageFilter.BoxBlur(max(8,min(gray.size)//55)))
    contrast=ImageChops.subtract(gray,local,offset=128)
    binary=contrast.point(lambda p:0 if p<123 else 255)
    return [('achtergrondcorrectie',normalized),('lokale drempel',binary)]

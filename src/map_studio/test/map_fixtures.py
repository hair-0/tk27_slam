"""Tiny nav2 map files for tests."""
from PIL import Image

MAP_YAML = ('image: {image}\nmode: trinary\nresolution: 0.05\n'
            'origin: [-1.0, -2.0, 0]\nnegate: 0\n'
            'occupied_thresh: 0.65\nfree_thresh: 0.25\n')


def write_map(d, name, size=(4, 3)):
    """Write <name>.pgm (all free) and <name>.yaml into directory d."""
    Image.new('L', size, 254).save(d / f'{name}.pgm')
    (d / f'{name}.yaml').write_text(MAP_YAML.format(image=f'{name}.pgm'))

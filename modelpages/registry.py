"""The models shown at /models/ (docs/MODELS.md).

Each entry is one folder, modelpages/site/<name>/, written by the source project's publish
script (for the geomorph sandbox: publish/to_site.py there), never edited here. The name is
the model's address, /models/<name>/, and is permanent once shared: redirect, never rename.

    title    the index's heading for it
    blurb    one or two sentences for the index
    source   the project it is built in
    added    date first published here
    listed   on the /models/ index (False: served, but only to whoever has the link)
"""

MODELS = {
    'buttressed-failure-style': {
        'title': 'Buttressed valley wall: three styles of failure under a thinning glacier',
        'blurb': ('One valley wall, three presumed landslides (flexural topple, rotation on a '
                  'circular slip surface, translation on a joint), each in rigid limit equilibrium. '
                  'The glacier buttresses the wall with its effective pressure; the factor of safety '
                  'of each is followed as the ice thins. Interactive, with a methods page and references.'),
        'source': 'geomorph_sandbox',
        'added': '2026-11-28',
        'listed': True,
    },
}

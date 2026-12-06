"""Kitchen staff order status package (JSON API only).

This package implements the kitchen side of the restaurant: staff sign in with
a shared PIN, view today's order queue on a status board, and advance orders
through the pending/working/finished lifecycle. The ``db`` module holds the
queue queries and status-transition rules, and the ``views`` module exposes
the Flask routes. The API blueprint serves JSON only; rendered staff pages are
kept minimal and share the same underlying data.
"""

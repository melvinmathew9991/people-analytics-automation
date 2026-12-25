"""Real-data track: US federal workforce data from OPM's Federal Workforce Data (FWD) site.

Source: https://data.opm.gov (record-level EHRI Status and Dynamics data, published by the US Office
of Personnel Management for analysts and researchers; no personally identifiable information, some
fields redacted under OPM's data release policy).

Each raw file is reduced to counts as soon as it is downloaded and then deleted, so no record-level
file is kept or redistributed. Published outputs are aggregates with the project's small-cell
suppression. The records carry no person ID, so the analysis is at department and segment level.
"""

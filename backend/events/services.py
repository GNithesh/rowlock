from django.db import transaction

from .models import Event, Seat, Section


def row_label(index):
    """0 -> A, 25 -> Z, 26 -> AA."""
    label = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        label = chr(65 + rest) + label
    return label


@transaction.atomic
def create_event(organiser, sections, **fields):
    """Create an event with every seat. Row letters continue across sections."""
    event = Event.objects.create(organiser=organiser, **fields)
    seats, next_row = [], 0
    for position, data in enumerate(sections):
        section = Section.objects.create(event=event, position=position, **data)
        for _ in range(section.rows):
            label = row_label(next_row)
            next_row += 1
            seats += [
                Seat(event=event, section=section, row=label, number=number)
                for number in range(1, section.seats_per_row + 1)
            ]
    Seat.objects.bulk_create(seats, batch_size=1000)
    return event

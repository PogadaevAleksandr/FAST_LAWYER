import React from 'react';

const formatSlot = (iso) => new Date(iso).toLocaleString('ru-RU', {
    weekday: 'short', day: '2-digit', month: '2-digit',
    hour: '2-digit', minute: '2-digit',
});

export default function SlotCalendar({ slots, onSelect, selectedId }) {
    if (!slots?.length) return <p>Нет свободных слотов.</p>;

    return (
        <div className="slot-grid">
            {slots.map((slot) => (
                <button
                    key={slot.id}
                    type="button"
                    onClick={() => onSelect(slot)}
                    className={`slot-card ${selectedId === slot.id ? 'slot-card-selected' : ''}`}
                    aria-pressed={selectedId === slot.id}
                >
                    <span className="slot-date">{formatSlot(slot.start_time)}</span>
                    <span className="slot-service">{slot.service_name}</span>
                    <span className="slot-price">
                        {slot.price != null ? `${slot.price} ₽` : 'цена уточняется'}
                    </span>
                    <span className="slot-action">
                        {selectedId === slot.id ? 'Выбрано' : 'Выбрать'}
                    </span>
                </button>
            ))}
        </div>
    );
}

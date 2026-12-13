import * as m from 'zigbee-herdsman-converters/lib/modernExtend';

/** @type {import('zigbee-herdsman-converters/lib/types').DefinitionWithExtend} */
export default {
    zigbeeModel: ['EarShot-C6'],
    model: 'EarShot-C6',
    vendor: 'Minaptic',
    description: 'EarShot Acoustic Sentinel (Smoke/CO/Glass IAS Alarm & Sound Detection)',
    extend: [
        m.iasZoneAlarm({
            zoneType: 'smoke',
            zoneAttributes: ['alarm_1', 'alarm_2', 'tamper', 'battery_low'],
        }),
        m.occupancy(),
    ],
};

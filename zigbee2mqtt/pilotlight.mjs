import * as m from 'zigbee-herdsman-converters/lib/modernExtend';

/** @type {import('zigbee-herdsman-converters/lib/types').DefinitionWithExtend} */
export default {
    zigbeeModel: ['PilotLight-C6'],
    model: 'PilotLight-C6',
    vendor: 'Minaptic',
    description: 'PilotLight Smart Nightlight & Grid Sentinel (Flashlight, RGB Nightlight, PIR Motion, Illuminance)',
    extend: [
        m.deviceEndpoints({
            endpoints: {
                flashlight: 1,
                nightlight: 2,
                sensors: 3,
            },
        }),
        m.light({
            endpointNames: ['flashlight'],
            powerOnBehavior: false,
            effect: false,
        }),
        m.light({
            endpointNames: ['nightlight'],
            color: {modes: ['xy', 'hs']},
            powerOnBehavior: false,
            effect: false,
        }),
        m.occupancy({
            endpointNames: ['sensors'],
        }),
        m.illuminance({
            endpointNames: ['sensors'],
        }),
    ],
};

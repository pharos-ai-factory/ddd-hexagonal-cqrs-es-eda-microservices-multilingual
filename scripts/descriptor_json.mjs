import protobuf from 'protobufjs';
import 'protobufjs/ext/descriptor/index.js';
import { readFileSync } from 'node:fs';

const root = protobuf.Root.fromDescriptor(readFileSync(0));
process.stdout.write(JSON.stringify(root.toJSON(), null, 2) + '\n');

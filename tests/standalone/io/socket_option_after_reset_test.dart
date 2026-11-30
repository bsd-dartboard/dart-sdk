// Copyright (c) 2026, the Dart project authors.  Please see the AUTHORS file
// for details. All rights reserved. Use of this source code is governed by a
// BSD-style license that can be found in the LICENSE file.

// Check that setting an option on a socket whose peer has reset the
// connection either succeeds or throws SocketException.closed(), and never
// throws the OSError (ECONNRESET) that some systems, FreeBSD for one, return
// before the event handler has reported the reset.

import 'dart:io';
import 'dart:typed_data';

import 'package:expect/async_helper.dart';
import 'package:expect/expect.dart';

// SO_LINGER is 13 on Linux and Android and 0x80 on the BSDs, macOS and
// Windows. Try the platform's value first.
final soLingerValues = Platform.isLinux || Platform.isAndroid
    ? const [13, 0x80]
    : const [0x80, 13];

// TCP_NODELAY is 1 everywhere.
const tcpNoDelay = 1;

// Makes close() reset the connection: SO_LINGER with l_onoff = 1 and
// l_linger = 0. struct linger has two ints, except on Windows, where it has
// two u_shorts.
void setLingerZero(RawSocket socket) {
  final fieldSize = Platform.isWindows ? 2 : 4;
  final linger = Uint8List(2 * fieldSize);
  final data = ByteData.sublistView(linger);
  if (fieldSize == 2) {
    data.setUint16(0, 1, Endian.host);
  } else {
    data.setUint32(0, 1, Endian.host);
  }
  OSError? lastError;
  for (final option in soLingerValues) {
    try {
      socket.setRawOption(
        RawSocketOption(RawSocketOption.levelSocket, option, linger),
      );
      return;
    } on OSError catch (e) {
      lastError = e;
    }
  }
  throw lastError!;
}

void expectSucceedsOrClosed(String what, void Function() setOption) {
  try {
    setOption();
  } on SocketException catch (e) {
    Expect.equals(
      const SocketException.closed().message,
      e.message,
      '$what after reset: $e',
    );
    Expect.isNull(e.osError, '$what after reset: $e');
  }
  // Any other exception, in particular OSError, fails the test.
}

void main() async {
  asyncStart();
  final server = await RawServerSocket.bind(InternetAddress.loopbackIPv4, 0);
  final accepted = server.first;
  final client = await RawSocket.connect(
    InternetAddress.loopbackIPv4,
    server.port,
  );
  final peer = await accepted;
  await server.close();

  setLingerZero(peer);
  peer.close();
  // Block this isolate (sleep, not await) while the event handler thread
  // closes the peer and the reset reaches the client. The event handler
  // can't report the reset to this isolate until it returns to the event
  // loop, so the options below are set on a socket that the kernel has reset
  // but that dart:io still sees as open.
  sleep(const Duration(milliseconds: 500));

  expectSucceedsOrClosed(
    'setOption',
    () => client.setOption(SocketOption.tcpNoDelay, true),
  );
  expectSucceedsOrClosed(
    'setRawOption',
    () => client.setRawOption(
      RawSocketOption.fromBool(RawSocketOption.levelTcp, tcpNoDelay, true),
    ),
  );

  await client.close();
  asyncEnd();
}

import Foundation

struct PrismZipEntry: Equatable {
    let path: String
    let data: Data

    init(path: String, data: Data) {
        self.path = path
        self.data = data
    }

    init(path: String, text: String) {
        self.init(path: path, data: Data(text.utf8))
    }
}

/// A small store-only ZIP writer.
///
/// DOCX is a ZIP package, and Word accepts stored (uncompressed) entries, so the
/// exporter needs no third-party dependency and no `/usr/bin/zip` subprocess.
/// Entries are written in the given order, which keeps the output deterministic
/// for tests.
enum PrismZipArchive {
    static func data(entries: [PrismZipEntry], modified: Date = Date()) -> Data {
        var output = Data()
        var centralDirectory = Data()
        let (dosTime, dosDate) = dosStamp(modified)

        for entry in entries {
            let name = Data(entry.path.utf8)
            let crc = crc32(entry.data)
            let offset = UInt32(output.count)

            output.appendUInt32(0x0403_4B50)          // local file header
            output.appendUInt16(20)                   // version needed
            output.appendUInt16(0x0800)               // UTF-8 names
            output.appendUInt16(0)                    // stored
            output.appendUInt16(dosTime)
            output.appendUInt16(dosDate)
            output.appendUInt32(crc)
            output.appendUInt32(UInt32(entry.data.count))
            output.appendUInt32(UInt32(entry.data.count))
            output.appendUInt16(UInt16(name.count))
            output.appendUInt16(0)
            output.append(name)
            output.append(entry.data)

            centralDirectory.appendUInt32(0x0201_4B50) // central directory
            centralDirectory.appendUInt16(20)         // version made by
            centralDirectory.appendUInt16(20)         // version needed
            centralDirectory.appendUInt16(0x0800)
            centralDirectory.appendUInt16(0)
            centralDirectory.appendUInt16(dosTime)
            centralDirectory.appendUInt16(dosDate)
            centralDirectory.appendUInt32(crc)
            centralDirectory.appendUInt32(UInt32(entry.data.count))
            centralDirectory.appendUInt32(UInt32(entry.data.count))
            centralDirectory.appendUInt16(UInt16(name.count))
            centralDirectory.appendUInt16(0)          // extra
            centralDirectory.appendUInt16(0)          // comment
            centralDirectory.appendUInt16(0)          // disk
            centralDirectory.appendUInt16(0)          // internal attributes
            centralDirectory.appendUInt32(0)          // external attributes
            centralDirectory.appendUInt32(offset)
            centralDirectory.append(name)
        }

        let centralOffset = UInt32(output.count)
        output.append(centralDirectory)
        output.appendUInt32(0x0605_4B50)              // end of central directory
        output.appendUInt16(0)
        output.appendUInt16(0)
        output.appendUInt16(UInt16(entries.count))
        output.appendUInt16(UInt16(entries.count))
        output.appendUInt32(UInt32(centralDirectory.count))
        output.appendUInt32(centralOffset)
        output.appendUInt16(0)
        return output
    }

    // MARK: - CRC32

    private static let crcTable: [UInt32] = {
        (0..<256).map { index -> UInt32 in
            var value = UInt32(index)
            for _ in 0..<8 {
                value = (value & 1) == 1 ? (0xEDB8_8320 ^ (value >> 1)) : (value >> 1)
            }
            return value
        }
    }()

    static func crc32(_ data: Data) -> UInt32 {
        var crc: UInt32 = 0xFFFF_FFFF
        for byte in data {
            crc = crcTable[Int((crc ^ UInt32(byte)) & 0xFF)] ^ (crc >> 8)
        }
        return crc ^ 0xFFFF_FFFF
    }

    // MARK: - DOS timestamp

    private static func dosStamp(_ date: Date) -> (time: UInt16, date: UInt16) {
        let calendar = Calendar(identifier: .gregorian)
        let components = calendar.dateComponents(
            [.year, .month, .day, .hour, .minute, .second],
            from: date
        )
        let year = max(1980, min(2107, components.year ?? 1980))
        let month = max(1, min(12, components.month ?? 1))
        let day = max(1, min(31, components.day ?? 1))
        let hour = max(0, min(23, components.hour ?? 0))
        let minute = max(0, min(59, components.minute ?? 0))
        let second = max(0, min(59, components.second ?? 0))
        let dosTime = UInt16((hour << 11) | (minute << 5) | (second / 2))
        let dosDate = UInt16(((year - 1980) << 9) | (month << 5) | day)
        return (dosTime, dosDate)
    }
}

private extension Data {
    mutating func appendUInt16(_ value: UInt16) {
        append(UInt8(value & 0xFF))
        append(UInt8((value >> 8) & 0xFF))
    }

    mutating func appendUInt32(_ value: UInt32) {
        append(UInt8(value & 0xFF))
        append(UInt8((value >> 8) & 0xFF))
        append(UInt8((value >> 16) & 0xFF))
        append(UInt8((value >> 24) & 0xFF))
    }
}

"""Check ad-hoc Mach-O page hashes, bundle resource seals and dylib linkage."""
import hashlib
import os
from pathlib import Path
import plistlib
import struct


def require(condition, message):
    if not condition:
        raise ValueError(message)


def slices(data):
    magic = data[:4]
    if magic == b'\xcf\xfa\xed\xfe':
        yield memoryview(data)
    elif magic in (b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
        count = struct.unpack_from('>I', data, 4)[0]
        layout = '>IIQQII' if magic.endswith(b'\xbf') else '>IIIII'
        step = struct.calcsize(layout)
        for index in range(count):
            cpu, _, start, length, *_ = struct.unpack_from(layout, data, 8 + index * step)
            section = memoryview(data)[start:start + length]
            require(section[:4] == b'\xcf\xfa\xed\xfe', 'malformed Mach-O slice')
            require(struct.unpack_from('<I', section, 4)[0] == cpu, 'incorrect Mach-O slice CPU')
            yield section


def verify_slice(data, contents, path, architecture, *, verify_root):
    _, cpu, _, file_type, number, size, _, _ = struct.unpack_from('<8I', data)
    cursor = 32
    signature_offset = signature_size = 0
    library_paths = []
    runtime_paths = []
    for _ in range(number):
        command, command_size = struct.unpack_from('<II', data, cursor)
        require(command_size >= 8, 'invalid Mach-O load command size')
        if command == 0x1d:
            signature_offset, signature_size = struct.unpack_from('<II', data, cursor + 8)
        if command in (0xc, 0x80000018, 0x8000001f, 0x20, 0x80000023, 0x8000001c):
            string_offset = struct.unpack_from('<I', data, cursor + 8)[0]
            value = bytes(data[cursor + string_offset:cursor + command_size]).split(b'\x00', 1)[0].decode()
            (runtime_paths if command == 0x8000001c else library_paths).append(value)
        cursor += command_size
    require(cursor == 32 + size, 'invalid Mach-O load command range')
    if cpu == architecture:
        binary_dir = path.parent if file_type == 2 else contents / 'Resources/runtime/python/bin'
        for library in library_paths:
            if library.startswith(('/usr/lib/', '/System/Library/')):
                continue
            candidates = [library]
            if library.startswith('@rpath/'):
                candidates = [f'{root}/{library[7:]}' for root in runtime_paths]
            resolved = [
                Path(candidate.replace('@loader_path/', f'{path.parent}/', 1)
                     .replace('@executable_path/', f'{binary_dir}/', 1)).resolve()
                for candidate in candidates
            ]
            require(any(candidate.is_relative_to(contents) and candidate.is_file() for candidate in resolved),
                    f'library is missing from the bundle: {library}')
    require(signature_offset + signature_size <= len(data) and signature_size > 12,
            'missing or invalid embedded signature')
    signature = data[signature_offset:signature_offset + signature_size]
    magic, size, number = struct.unpack_from('>III', signature)
    require(magic == 0xfade0cc0 and size <= signature_size, 'invalid signature SuperBlob')

    blobs = {}
    for index in range(number):
        slot, location = struct.unpack_from('>II', signature, 12 + 8 * index)
        magic, blob_size = struct.unpack_from('>II', signature, location)
        require(location + blob_size <= size, 'invalid signature blob range')
        blobs[slot] = (magic, signature[location:location + blob_size])

    require(0 in blobs, 'missing primary CodeDirectory')
    primary_hash = None
    for slot, (magic, directory) in blobs.items():
        if magic != 0xfade0c02:
            continue
        _, _, _, flags, hash_offset, id_offset, n_special, n_code, code_limit = struct.unpack_from('>9I', directory)
        digest_size, digest_type, _, log_page_size = struct.unpack_from('>4B', directory, 36)
        digest_algorithm = {1: 'sha1', 2: 'sha256', 3: 'sha256', 4: 'sha384'}[digest_type]
        page_size = 2 ** log_page_size if log_page_size else code_limit
        require(flags & 0x02 and not flags & 0x20000, 'invalid ad-hoc flags')
        require(code_limit == signature_offset and n_code == (code_limit + page_size - 1) // page_size,
                'code pages do not cover the executable')
        require(hash_offset + n_code * digest_size <= len(directory), 'invalid CodeDirectory hash range')
        for index in range(n_code):
            page = data[index * page_size:min((index + 1) * page_size, code_limit)]
            expected = hashlib.new(digest_algorithm, page).digest()[:digest_size]
            hash_start = hash_offset + index * digest_size
            require(directory[hash_start:hash_start + digest_size] == expected, f'code page {index} hash mismatch')

        if verify_root:
            require(bytes(directory[id_offset:]).split(b'\x00', 1)[0] == b'org.tonerelay.desktop',
                    'incorrect CodeDirectory identifier')
            require(n_special >= 3, 'missing app bundle seal')
            for special_slot, name in ((1, 'Info.plist'), (3, '_CodeSignature/CodeResources')):
                expected = hashlib.new(digest_algorithm, (contents / name).read_bytes()).digest()[:digest_size]
                hash_start = hash_offset - special_slot * digest_size
                require(directory[hash_start:hash_start + digest_size] == expected, f'{name} hash mismatch')
            if slot == 0:
                primary_hash = hashlib.new(digest_algorithm, directory).hexdigest()[:40]
    return cpu, primary_hash


def verify_resources(directory):
    code_resources = plistlib.loads((directory / '_CodeSignature/CodeResources').read_bytes())
    records = code_resources['files2']
    for relative, record in records.items():
        path = directory / relative
        if 'symlink' in record:
            require(path.is_symlink() and os.readlink(path) == record['symlink'], f'{path} symlink changed')
            require(path.resolve(strict=True).is_relative_to(directory), f'{path} symlink leaves bundle')
        else:
            with path.open('rb') as source:
                digest = hashlib.file_digest(source, 'sha256').digest()
            require(digest == record['hash2'], f'{path} resource hash mismatch')
    return records


def verify_app(contents, target):
    architecture = 0x100000c if target == 'Mac_AppleSilicon' else 0x1000007
    info = plistlib.loads((contents / 'Info.plist').read_bytes())
    require(info['CFBundleShortVersionString'] == '2.0.0', 'incorrect release version')
    require(info['CFBundlePackageType'] == 'APPL', 'incorrect bundle type')
    launcher = contents / 'MacOS' / info['CFBundleExecutable']
    python = contents / 'Resources/runtime/python/bin/python3.12'
    dnglab = contents / 'Resources/tone_relay/assets/dnglab'
    for executable in (launcher, python, dnglab):
        require(executable.is_file() and os.access(executable, os.X_OK), f'{executable} is not executable')
        require(architecture in [struct.unpack_from('<I', s, 4)[0] for s in slices(executable.read_bytes())],
                f'{executable} has the wrong architecture')
    records = verify_resources(contents)
    framework_count = 0
    for framework in contents.rglob('*.framework'):
        require((framework / 'Versions/Current').is_symlink(), f'{framework} has no version link')
        require((framework / framework.stem).is_symlink(), f'{framework} has no binary link')
        require((framework / 'Resources').is_symlink(), f'{framework} has no resources link')
        require((framework / 'Versions/A/_CodeSignature/CodeResources').is_file(),
                f'{framework} is not sealed')
        verify_resources(framework / 'Versions/A')
        framework_count += 1
    macho_count = 0
    primary_hash = None
    for path in contents.rglob('*'):
        if path.is_symlink() or path.is_file():
            relative = str(path.relative_to(contents))
            if relative not in ('Info.plist', '_CodeSignature/CodeResources', f'MacOS/{launcher.name}'):
                require(relative in records, f'{path} is not included in the app seal')
        if not path.is_file() or path.is_symlink():
            continue
        with path.open('rb') as source:
            if source.read(4) not in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf'):
                continue
        architectures = []
        for section in slices(path.read_bytes()):
            try:
                cpu, code_hash = verify_slice(section, contents, path, architecture, verify_root=path == launcher)
            except ValueError as error:
                raise ValueError(f'{path}: {error}') from error
            architectures.append(cpu)
            if code_hash:
                primary_hash = code_hash
        require(architecture in architectures, f'{path} cannot run on its target architecture')
        macho_count += 1
    require(primary_hash is not None, 'no app seal hash')
    return f'{target}: {len(records)} sealed items, {framework_count} frameworks, {macho_count} Mach-O files, CDHash {primary_hash}'

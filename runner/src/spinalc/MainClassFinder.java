package spinalc;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.stream.Stream;

public final class MainClassFinder {
    private static final int CLASSFILE_MAGIC = 0xCAFEBABE;
    private static final int ACC_PUBLIC = 0x0001;
    private static final int ACC_STATIC = 0x0008;

    private MainClassFinder() {
    }

    public static List<String> findMainClasses(Path classesDir) throws IOException {
        if (!Files.isDirectory(classesDir)) {
            return List.of();
        }
        Set<String> rawMatches = new HashSet<>();
        try (Stream<Path> walk = Files.walk(classesDir)) {
            List<Path> classFiles = walk
                    .filter(p -> Files.isRegularFile(p) && p.getFileName().toString().endsWith(".class"))
                    .toList();
            for (Path cf : classFiles) {
                String mainClass = inspectClassFile(cf);
                if (mainClass != null) {
                    rawMatches.add(mainClass);
                }
            }
        }

        // Prefer Scala mirror class Foo over Foo$ when both define static main
        List<String> filtered = new ArrayList<>();
        for (String name : rawMatches) {
            if (name.endsWith("$") && rawMatches.contains(name.substring(0, name.length() - 1))) {
                continue;
            }
            filtered.add(name);
        }
        Collections.sort(filtered);
        return filtered;
    }

    public static String inspectClassFile(Path classFile) throws IOException {
        try (DataInputStream in = new DataInputStream(new BufferedInputStream(Files.newInputStream(classFile)))) {
            int magic;
            try {
                magic = in.readInt();
            } catch (EOFException e) {
                return null;
            }
            if (magic != CLASSFILE_MAGIC) {
                return null;
            }
            in.readUnsignedShort(); // minor_version
            in.readUnsignedShort(); // major_version

            int cpCount = in.readUnsignedShort();
            String[] utf8 = new String[cpCount];
            int[] classNameIdx = new int[cpCount];

            for (int i = 1; i < cpCount; i++) {
                int tag = in.readUnsignedByte();
                switch (tag) {
                    case 1 -> utf8[i] = in.readUTF(); // CONSTANT_Utf8
                    case 3, 4, 9, 10, 11, 12, 17, 18 -> skipFully(in, 4);
                    case 5, 6 -> { // Long, Double occupy two constant pool entries
                        skipFully(in, 8);
                        i++;
                    }
                    case 7 -> classNameIdx[i] = in.readUnsignedShort(); // CONSTANT_Class
                    case 8, 16, 19, 20 -> skipFully(in, 2);
                    case 15 -> skipFully(in, 3); // CONSTANT_MethodHandle
                    default -> throw new IOException("Unsupported constant pool tag " + tag + " in " + classFile);
                }
            }

            in.readUnsignedShort(); // access_flags
            int thisClassIdx = in.readUnsignedShort();
            in.readUnsignedShort(); // super_class

            int interfacesCount = in.readUnsignedShort();
            skipFully(in, interfacesCount * 2L);

            int fieldsCount = in.readUnsignedShort();
            for (int i = 0; i < fieldsCount; i++) {
                skipFully(in, 6);
                skipAttributes(in);
            }

            int methodsCount = in.readUnsignedShort();
            boolean hasMain = false;
            for (int i = 0; i < methodsCount; i++) {
                int accessFlags = in.readUnsignedShort();
                int nameIndex = in.readUnsignedShort();
                int descIndex = in.readUnsignedShort();
                skipAttributes(in);

                boolean isPublicStatic = (accessFlags & (ACC_PUBLIC | ACC_STATIC)) == (ACC_PUBLIC | ACC_STATIC);
                if (isPublicStatic
                        && nameIndex > 0 && nameIndex < cpCount
                        && descIndex > 0 && descIndex < cpCount
                        && "main".equals(utf8[nameIndex])
                        && "([Ljava/lang/String;)V".equals(utf8[descIndex])) {
                    hasMain = true;
                    break;
                }
            }

            if (!hasMain) {
                return null;
            }
            if (thisClassIdx <= 0 || thisClassIdx >= cpCount) {
                return null;
            }
            int nameIdx = classNameIdx[thisClassIdx];
            if (nameIdx <= 0 || nameIdx >= cpCount) {
                return null;
            }
            String internalName = utf8[nameIdx];
            return internalName == null ? null : internalName.replace('/', '.');
        }
    }

    private static void skipAttributes(DataInputStream in) throws IOException {
        int attrCount = in.readUnsignedShort();
        for (int j = 0; j < attrCount; j++) {
            skipFully(in, 2); // attribute_name_index
            long attrLen = Integer.toUnsignedLong(in.readInt());
            skipFully(in, attrLen);
        }
    }

    private static void skipFully(DataInputStream in, long bytes) throws IOException {
        long remaining = bytes;
        while (remaining > 0) {
            long skipped = in.skip(remaining);
            if (skipped <= 0) {
                if (in.read() == -1) {
                    throw new IOException("Unexpected EOF while skipping bytecode");
                }
                remaining--;
            } else {
                remaining -= skipped;
            }
        }
    }
}

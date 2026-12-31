// MotionForge 0.2.0 | MIT | Runtime reader for pack-rig and combat clips.
using System;
using System.Collections.Generic;
using System.IO;
using System.Numerics;
using System.Text;

namespace MotionForge
{
    public sealed class MotionForgeRig
    {
        public readonly struct Pose
        {
            public readonly Vector3 Offset;
            public readonly Quaternion Rotation;

            public Pose(Vector3 offset, Quaternion rotation)
            {
                Offset = offset;
                Rotation = rotation;
            }
        }

        public sealed class Track
        {
            public readonly string Name;
            public readonly int Frames;
            public readonly bool Looped;
            private readonly int width;
            private readonly Pose[] keys;

            internal Track(string name, int frames, bool looped, int bones)
            {
                Name = name;
                Frames = frames;
                Looped = looped;
                width = bones;
                keys = new Pose[frames * bones];
            }

            internal void ReadKeys(BinaryReader reader)
            {
                for (int i = 0; i < keys.Length; i++)
                {
                    var p = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                    var q = new Quaternion(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                    Require(p.LengthSquared() <= 10000 && Math.Abs(q.LengthSquared() - 1) < .0001f);
                    keys[i] = new Pose(p, q);
                }
                if (!Looped) return;
                for (int i = 0; i < width; i++)
                {
                    var a = Key(0, i);
                    var b = Key(Frames - 1, i);
                    Require(Vector3.Distance(a.Offset, b.Offset) <= .00001f &&
                        Math.Abs(Quaternion.Dot(a.Rotation, b.Rotation)) >= .99999f);
                }
            }

            public Pose Key(int frame, int bone)
            {
                if ((uint)frame >= Frames || (uint)bone >= width) throw new ArgumentOutOfRangeException();
                return keys[frame * width + bone];
            }

            // Random access keeps repeated frames and backwards seeks deterministic.
            public Pose Sample(float phase, int bone)
            {
                if (float.IsNaN(phase) || float.IsInfinity(phase)) throw new ArgumentOutOfRangeException(nameof(phase));
                float t = Looped ? phase - (float)Math.Floor(phase) : Math.Clamp(phase, 0, 1);
                float index = t * (Frames - 1);
                int i = Math.Min(Frames - 2, (int)index);
                Pose a = Key(i, bone), b = Key(i + 1, bone);
                return new Pose(Vector3.Lerp(a.Offset, b.Offset, index - i),
                    Quaternion.Lerp(a.Rotation, b.Rotation, index - i));
            }
        }

        public int FramesPerSecond { get; private set; }
        public string[] Bones { get; private set; }
        public Track[] Tracks { get; private set; }

        private MotionForgeRig() { }

        // Resolve once at load time. Runtime-only joints (e.g. facial controls)
        // keep their own animation. Never infer identity from array length.
        public int[] MapBones(IReadOnlyList<string> skeleton)
        {
            if (skeleton == null) throw new ArgumentNullException(nameof(skeleton));
            var index = new Dictionary<string, int>(StringComparer.Ordinal);
            for (int i = 0; i < skeleton.Count; i++)
            {
                string name = skeleton[i];
                if (string.IsNullOrWhiteSpace(name) || index.ContainsKey(name))
                    throw new ArgumentException($"Missing or duplicate joint name at {i}.", nameof(skeleton));
                index.Add(name, i);
            }
            var map = new int[Bones.Length];
            for (int i = 0; i < map.Length; i++)
                if (!index.TryGetValue(Bones[i], out map[i]))
                    throw new InvalidDataException($"Missing MotionForge bone '{Bones[i]}'.");
            return map;
        }

        private static void Require(bool valid)
        {
            if (!valid) throw new InvalidDataException("Invalid MotionForge MFR2 clip.");
        }

        private static string Name(BinaryReader reader, HashSet<string> seen)
        {
            int length = reader.ReadInt32();
            Require(length > 0 && length <= 255);
            byte[] raw = reader.ReadBytes(length);
            Require(raw.Length == length);
            string label = new UTF8Encoding(false, true).GetString(raw);
            Require(!string.IsNullOrWhiteSpace(label) && !label.Contains('\0') && seen.Add(label));
            return label;
        }

        public static MotionForgeRig Read(byte[] data)
        {
            using var stream = new MemoryStream(data, false);
            using var reader = new BinaryReader(stream);
            Require(reader.ReadUInt32() == 0x3252464D);
            int fps = reader.ReadInt32(), joints = reader.ReadInt32(), count = reader.ReadInt32();
            Require(fps >= 1 && fps <= 240 && joints >= 1 && joints <= 256 && count >= 1 && count <= 256);
            var result = new MotionForgeRig { FramesPerSecond = fps, Bones = new string[joints], Tracks = new Track[count] };
            var seen = new HashSet<string>(StringComparer.Ordinal);
            for (int i = 0; i < joints; i++) result.Bones[i] = Name(reader, seen);
            seen.Clear();
            long expected = 0;
            for (int i = 0; i < count; i++)
            {
                string name = Name(reader, seen);
                int frames = reader.ReadInt32(), loop = reader.ReadInt32();
                Require(frames >= 2 && frames <= 100000 && (loop == 0 || loop == 1));
                expected += (long)frames * joints * 28;
                Require(expected <= 128000000 && expected <= stream.Length - stream.Position);
                result.Tracks[i] = new Track(name, frames, loop == 1, joints);
            }
            Require(expected == stream.Length - stream.Position);
            foreach (var track in result.Tracks) track.ReadKeys(reader);
            return result;
        }
    }
}
